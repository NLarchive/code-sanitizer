"""Bounded HTTPS transport for OpenAI-compatible text providers."""

import json
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from ..errors import ProviderHTTPError
from .http_transport import NoRedirect
from .rate_limit import retry_delay


def read_stream(response, deadline):
    size = 0
    parts = []
    usage = None
    finish = None
    while True:
        if time.monotonic() >= deadline:
            raise TimeoutError("External completion exceeded its streaming deadline")
        line = response.readline(2097153 - size)
        size += len(line)
        if size > 2097152:
            raise RuntimeError("Provider stream exceeds 2 MiB")
        if not line:
            raise RuntimeError("Provider stream ended without [DONE]")
        if not line.startswith(b"data:"):
            continue
        value = line[5:].strip()
        if value == b"[DONE]":
            break
        try:
            data = json.loads(value)
            usage = data.get("usage") or usage
            for choice in data.get("choices", []):
                delta = choice.get("delta") or {}
                if delta.get("refusal") or delta.get("tool_calls"):
                    raise RuntimeError("Provider returned non-text output")
                if delta.get("content"):
                    parts.append(delta["content"])
                finish = choice.get("finish_reason") or finish
        except (ValueError, TypeError, AttributeError):
            raise RuntimeError("Invalid provider stream event") from None
    return {
        "choices": [{"finish_reason": finish, "message": {"content": "".join(parts)}}],
        "usage": usage,
    }


def chat_completion(
    endpoint, key, payload, *, provider, budget, retry_limit, events, timeout=120
):
    if type(timeout) is not int or not 1 <= timeout <= 300:
        raise ValueError("External inference timeout must be an integer in 1..300")
    streaming = payload.get("stream") is True
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "External inference requires an HTTPS endpoint without credentials, query or fragment"
        )
    request = Request(
        endpoint,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if streaming else "application/json",
        },
    )
    opener = build_opener(NoRedirect())

    def record(**fields):
        events.append({"provider": provider, **fields})
        del events[:-100]

    for attempt in range(2):
        if budget is not None:
            budget.acquire(
                lambda delay: record(
                    reason="request_budget",
                    requests_per_minute=budget.limit,
                    wait_seconds=round(delay, 3),
                )
            )
        try:
            deadline = time.monotonic() + timeout
            with opener.open(request, timeout=timeout) as response:
                record(http_status=response.status)
                if streaming:
                    data = read_stream(response, deadline)
                else:
                    raw = response.read(2097153)
            break
        except HTTPError as exc:
            status = exc.code
            delay = retry_delay(exc.headers, retry_limit)
            record(http_status=status)
            exc.close()
            if status != 429:
                raise ProviderHTTPError(
                    status, f"{provider} API returned HTTP {status}"
                ) from None
            if attempt or delay > retry_limit:
                raise ProviderHTTPError(
                    status, f"{provider} rate limit (HTTP 429); retry after {delay:g}s"
                ) from None
            record(reason="http_429", wait_seconds=delay)
            time.sleep(delay)
    try:
        if not streaming:
            if len(raw) > 2097152:
                raise RuntimeError("Provider response exceeds 2 MiB")
            data = json.loads(raw)
        choice = data["choices"][0]
        message = choice["message"]
        content = message["content"]
        usage = data.get("usage")
        record(
            finish_reason=choice.get("finish_reason"),
            usage=usage if isinstance(usage, dict) else None,
        )
        if (
            choice.get("finish_reason") != "stop"
            or message.get("refusal")
            or message.get("tool_calls")
        ):
            raise RuntimeError("Provider returned no complete text response")
    except (ValueError, KeyError, TypeError, IndexError):
        raise RuntimeError("Invalid provider completion response") from None
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Provider returned no complete text response")
    return content, usage if isinstance(usage, dict) else None
