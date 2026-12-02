"""Client for a local OpenAI-compatible gateway (loopback only, sequential, bounded retries)."""

import json
import hashlib
import os
from ..assessment import inference_issue
from .http_transport import NoRedirect
from .rate_limit import retry_delay, shared_budget
import threading
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler

_LOCK = threading.RLock()
DEFAULT_BASE_URL = "http://127.0.0.1:8000/v1"


def create_client(*, card_name=None):
    """For loopback inference, the selection names the served model ID."""
    limit = os.getenv("CODE_SANITIZER_LOCAL_RPM")
    return LocalClient(
        base_url=os.getenv("CODE_SANITIZER_LOCAL_URL", DEFAULT_BASE_URL),
        stream=True,
        thinking=False,
        requests_per_minute=int(limit) if limit is not None else None,
        model=card_name,
    )


class LocalClient:
    def __init__(
        self,
        base_url=DEFAULT_BASE_URL,
        timeout=180,
        attempts=4,
        stream=False,
        thinking=None,
        requests_per_minute=None,
        model=None,
    ):
        parsed = urlsplit(base_url)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in ("127.0.0.1", "::1", "localhost")
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "Local inference requires a loopback HTTP URL without credentials/query"
            )
        if (
            type(timeout) not in (int, float)
            or not 0 < timeout <= 300
            or type(attempts) is not int
            or not 1 <= attempts <= 4
        ):
            raise ValueError("timeout must be 0..300 seconds; attempts must be 1..4")
        if type(stream) is not bool:
            raise ValueError("stream must be a boolean")
        if thinking is not None and type(thinking) is not bool:
            raise ValueError("thinking must be boolean or None")
        self.thinking = thinking
        self.stream = stream
        self.base_url = base_url.rstrip("/")
        self.budget = (
            shared_budget(self.base_url, requests_per_minute)
            if requests_per_minute is not None
            else None
        )
        self.timeout = timeout
        self.attempts = attempts
        self.requests = 0
        self.usage = []
        if model is not None and (not isinstance(model, str) or not model.strip()):
            raise ValueError("Local model must be a nonempty model ID")
        self.configured_model = model
        self.model = model
        self.events = []
        self._transport_metrics = {}
        # Never forward local code to a proxy or follow redirects elsewhere.
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def _admit(self):
        if self.budget is not None:
            self.budget.acquire(
                lambda delay: self._transport_metrics.setdefault(
                    "rate_waits", []
                ).append({"reason": "request_budget", "wait_seconds": round(delay, 3)})
            )

    def _wait_to_retry(self, exc):
        delay = retry_delay(exc.headers, 4)
        if delay > 60:
            raise RuntimeError(f"Local gateway HTTP {exc.code}; retry after {delay:g}s")
        self._transport_metrics.setdefault("rate_waits", []).append(
            {"reason": f"http_{exc.code}", "wait_seconds": delay}
        )
        time.sleep(delay)

    def _request(self, path, payload=None):
        request = Request(
            self.base_url + path,
            data=None if payload is None else json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer local",
            },
        )
        with _LOCK:
            for attempt in range(self.attempts):
                try:
                    self._admit()
                    self._transport_metrics["http_attempts"] = (
                        self._transport_metrics.get("http_attempts", 0) + 1
                    )
                    with self.opener.open(request, timeout=self.timeout) as response:
                        data = response.read(2097153)
                        if len(data) > 2097152:
                            raise RuntimeError("Gateway response exceeds 2 MiB")
                        try:
                            parsed = json.loads(data)
                        except (ValueError, UnicodeError) as exc:
                            raise RuntimeError("Gateway returned invalid JSON") from exc
                        if not isinstance(parsed, dict):
                            raise RuntimeError(
                                "Gateway returned a non-object JSON response"
                            )
                        return parsed
                except HTTPError as exc:
                    status = exc.code
                    self._transport_metrics.setdefault("retry_statuses", []).append(
                        status
                    )
                    exc.close()
                    if status not in (429, 503) or attempt + 1 == self.attempts:
                        raise
                    self._wait_to_retry(exc)
                except HTTPException as exc:
                    raise RuntimeError(
                        f"Gateway transport failed: {type(exc).__name__}"
                    ) from exc

        raise RuntimeError("Gateway request exhausted without a response")

    def _stream_completion(self, payload):
        payload = dict(payload, stream=True, stream_options={"include_usage": True})
        request = Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer local",
            },
        )
        with _LOCK:
            for attempt in range(self.attempts):
                try:
                    self._admit()
                    self._transport_metrics["http_attempts"] = (
                        self._transport_metrics.get("http_attempts", 0) + 1
                    )
                    response = self.opener.open(request, timeout=self.timeout)
                    break
                except HTTPError as exc:
                    status = exc.code
                    self._transport_metrics.setdefault("retry_statuses", []).append(
                        status
                    )
                    exc.close()
                    if status not in (429, 503) or attempt + 1 == self.attempts:
                        raise
                    self._wait_to_retry(exc)
            else:
                raise RuntimeError("Gateway stream exhausted retries")
            content, usage, finish, total = [], {}, None, 0
            stream_started = time.perf_counter()
            first_content = False
            try:
                with response:
                    while True:
                        line = response.readline(2097153)
                        if not line:
                            raise RuntimeError("Gateway stream ended without [DONE]")
                        total += len(line)
                        if total > 2097152:
                            raise RuntimeError("Gateway stream exceeds 2 MiB")
                        if not line.startswith(b"data:"):
                            continue
                        data = line[5:].strip()
                        if data == b"[DONE]":
                            break
                        event = json.loads(data)
                        if not isinstance(event, dict):
                            raise RuntimeError("Invalid streaming event")
                        if event.get("usage") is not None:
                            usage = event["usage"]
                        for choice in event.get("choices", []):
                            if choice.get("index", 0) != 0:
                                continue
                            delta = choice.get("delta", {})
                            if delta.get("tool_calls") or delta.get("refusal"):
                                raise RuntimeError(
                                    "Gateway stream returned tools or refusal"
                                )
                            text = delta.get("content")
                            if text is not None:
                                if not isinstance(text, str):
                                    raise RuntimeError("Invalid streaming text")
                                if text and not first_content:
                                    self._transport_metrics["first_content_ms"] = round(
                                        (time.perf_counter() - stream_started) * 1000, 3
                                    )
                                    first_content = True
                                content.append(text)
                            if choice.get("finish_reason") is not None:
                                finish = choice["finish_reason"]
            except (ValueError, TypeError, AttributeError, HTTPException) as exc:
                raise RuntimeError("Invalid or interrupted gateway stream") from exc
            self._transport_metrics.update(
                response_bytes=total, finish_reason=finish, usage=usage
            )
            return {
                "choices": [
                    {"finish_reason": finish, "message": {"content": "".join(content)}}
                ],
                "usage": usage,
            }

    def _generate(self, prompt, max_tokens=4096):
        if type(max_tokens) is not int or not 1 <= max_tokens <= 16384:
            raise ValueError("max_tokens must be 1..16384")
        if (
            not isinstance(prompt, str)
            or not prompt.strip()
            or len(prompt.encode("utf-8")) > 2097152
        ):
            raise ValueError("prompt must be nonempty UTF-8 text no larger than 2 MiB")
        with _LOCK:
            models = self._request("/models").get("data", [])
            model_ids = (
                [
                    item["id"]
                    for item in models
                    if isinstance(item, dict)
                    and isinstance(item.get("id"), str)
                    and item["id"].strip()
                ]
                if isinstance(models, list)
                else []
            )
            if not model_ids:
                raise RuntimeError("Gateway reports no valid loaded model")
            if (
                self.configured_model is not None
                and self.configured_model not in model_ids
            ):
                raise RuntimeError(
                    "Configured model is not loaded on the loopback gateway"
                )
            self.model = self.configured_model or model_ids[0]
            self.requests += 1
            payload = {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "temperature": 0,
            }
            if self.thinking is not None:
                payload["chat_template_kwargs"] = {"enable_thinking": self.thinking}
            response = (
                self._stream_completion(payload)
                if self.stream
                else self._request("/chat/completions", payload)
            )
            self._transport_metrics["finish_reason"] = (
                response.get("choices", [{}])[0].get("finish_reason")
                if isinstance(response.get("choices"), list)
                and response["choices"]
                and isinstance(response["choices"][0], dict)
                else None
            )
            usage = response.get("usage") or {}
            if not isinstance(usage, dict):
                raise RuntimeError("Gateway returned invalid token usage")
            self.usage.append(usage)
            del self.usage[:-100]
            choices = response.get("choices")
            if (
                not isinstance(choices, list)
                or not choices
                or not isinstance(choices[0], dict)
            ):
                raise RuntimeError("Gateway returned no valid completion choice")
            choice = choices[0]
            if choice.get("finish_reason") != "stop":
                raise RuntimeError(
                    f"Generation incomplete: finish_reason={choice.get('finish_reason')!r}"
                )
            message = choice.get("message")
            if (
                not isinstance(message, dict)
                or message.get("refusal")
                or message.get("tool_calls")
            ):
                raise RuntimeError("Gateway returned a refusal or non-text response")
            text = message.get("content")
            if not isinstance(text, str) or not text.strip():
                raise RuntimeError("Gateway returned no code")
            return text

    def generate(self, prompt, max_tokens=4096):
        started = time.perf_counter()
        self._transport_metrics = {"http_attempts": 0, "retry_statuses": []}
        event = {
            "gateway": self.base_url,
            "transport": "sse" if self.stream else "json",
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()
            if isinstance(prompt, str)
            else None,
            "max_tokens": max_tokens,
            "thinking": self.thinking,
        }
        try:
            result = self._generate(prompt, max_tokens)
            event.update(status="completed", finish_reason="stop", usage=self.usage[-1])
            return result
        except Exception as exc:
            event.update(
                status="failed",
                issue=inference_issue(exc),
                exception_type=type(exc).__name__,
                error=str(exc)[:500],
            )
            raise
        finally:
            event.update(self._transport_metrics)
            event.update(
                model=self.model,
                duration_ms=round((time.perf_counter() - started) * 1000, 3),
            )
            self.events.append(event)
            del self.events[:-100]
