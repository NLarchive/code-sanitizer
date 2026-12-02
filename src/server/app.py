"""Authenticated loopback REST adapter. Launch with a single Uvicorn worker."""

import asyncio
import hmac
import json
import os
from threading import BoundedSemaphore

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .service import BusyError, Service
from ..schemas import Report

MAX_BODY_BYTES = 2 * 1024 * 1024  # allows escaped JSON for 256 KiB source


class SanitizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_code: str = Field(max_length=262144)

    @field_validator("source_code")
    @classmethod
    def valid_utf8(cls, value):
        try:
            value.encode("utf-8")
        except UnicodeError as exc:
            raise ValueError("source_code must be valid UTF-8") from exc
        return value


class RepairRequest(SanitizeRequest):
    max_attempts: int = Field(default=1, ge=0, le=3)


class Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    checks: list[str] = Field(default_factory=list, max_length=64)


class ProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    files: dict[str, str] = Field(min_length=1, max_length=32)
    contracts: dict[str, dict[str, str]] = Field(min_length=1, max_length=32)
    requirements: list[Requirement] = Field(min_length=1, max_length=128)
    evidence: dict[str, dict] = Field(default_factory=dict, max_length=256)
    rendered_html: str | None = Field(default=None, max_length=262144)
    attempts: list[dict] = Field(default_factory=list, max_length=32)


class RepairResponse(BaseModel):
    report: Report
    model: str | None
    usage: list[dict]
    inference_events: list[dict] = Field(default_factory=list)


class RequestBoundary:
    def __init__(self, app, token):
        self.app, self.token = app, token
        self.capacity = BoundedSemaphore(4)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        provided = headers.get(b"authorization", b"")
        expected = ("Bearer " + self.token).encode()
        if not hmac.compare_digest(provided, expected):
            return await JSONResponse({"detail": "Bearer token required"}, 401)(
                scope, receive, send
            )
        origin = headers.get(b"origin")
        if origin is not None and origin != b"http://" + headers.get(b"host", b""):
            return await JSONResponse(
                {"detail": "Cross-origin requests unsupported"}, 403
            )(scope, receive, send)
        if (
            headers.get(b"content-type", b"").split(b";", 1)[0].strip().lower()
            != b"application/json"
        ):
            return await JSONResponse({"detail": "Use application/json"}, 415)(
                scope, receive, send
            )
        if b"content-encoding" in headers:
            return await JSONResponse(
                {"detail": "Encoded request bodies are unsupported"}, 415
            )(scope, receive, send)
        if not self.capacity.acquire(blocking=False):
            return await JSONResponse(
                {"detail": "Server busy"}, 429, headers={"Retry-After": "4"}
            )(scope, receive, send)
        try:
            chunks, size = [], 0
            try:
                async with asyncio.timeout(10):
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        body = message.get("body", b"")
                        size += len(body)
                        if size > MAX_BODY_BYTES:
                            return await JSONResponse(
                                {"detail": "Request body too large"}, 413
                            )(scope, receive, send)
                        chunks.append(body)
                        if not message.get("more_body", False):
                            break
            except TimeoutError:
                return await JSONResponse({"detail": "Request body timeout"}, 408)(
                    scope, receive, send
                )
            try:
                b"".join(chunks).decode("utf-8")
            except UnicodeError:
                return await JSONResponse({"detail": "Body must be valid UTF-8"}, 400)(
                    scope, receive, send
                )
            try:
                parsed = json.loads(b"".join(chunks))
                pending = [(parsed, 0)]
                while pending:
                    value, depth = pending.pop()
                    if isinstance(value, (dict, list)):
                        if depth >= 64:
                            raise RecursionError("JSON nesting exceeds 64 levels")
                        children = value.values() if isinstance(value, dict) else value
                        pending.extend((child, depth + 1) for child in children)
            except RecursionError:
                return await JSONResponse({"detail": "JSON nesting too deep"}, 400)(
                    scope, receive, send
                )
            except ValueError:
                return await JSONResponse({"detail": "Invalid JSON body"}, 422)(
                    scope, receive, send
                )
            delivered = False

            async def bounded_receive():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {
                        "type": "http.request",
                        "body": b"".join(chunks),
                        "more_body": False,
                    }
                return await receive()

            await self.app(scope, bounded_receive, send)
        finally:
            self.capacity.release()


def create_app(token=None, service=None):
    token = token if token is not None else os.getenv("CODE_SANITIZER_API_TOKEN", "")
    if (
        not isinstance(token, str)
        or len(token) < 32
        or not token.isascii()
        or any(c.isspace() for c in token)
    ):
        raise ValueError(
            "Set CODE_SANITIZER_API_TOKEN to at least 32 non-whitespace ASCII characters"
        )
    service = service or Service()
    app = FastAPI(
        title="Local Code Sanitizer",
        version="0.1.0",
        description="Preflight only. Acceptance does not authorize host execution.",
    )
    app.add_middleware(RequestBoundary, token=token)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"]
    )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Avoid reflecting submitted source or invalid control characters in errors.
        return JSONResponse(
            {
                "detail": [
                    {"loc": e["loc"], "type": e["type"], "msg": e["msg"]}
                    for e in exc.errors()
                ]
            },
            422,
        )

    @app.exception_handler(BusyError)
    async def busy(request, exc):
        return JSONResponse({"detail": str(exc)}, 429, headers={"Retry-After": "4"})

    @app.get("/health")
    async def health():
        return {
            "status": "alive",
            "service": "code_sanitizer",
            "inference_readiness_checked": False,
        }

    @app.post("/api/v1/sanitize", response_model=Report)
    async def sanitize_code(payload: SanitizeRequest):
        report = await run_in_threadpool(service.sanitize, payload.source_code)
        status = 503 if any(d["tool"] == "tool" for d in report["diagnostics"]) else 200
        return JSONResponse(report, status)

    @app.post("/api/v1/repair", response_model=RepairResponse)
    async def repair_code(payload: RepairRequest):
        result = await run_in_threadpool(
            service.repair, payload.source_code, payload.max_attempts
        )
        status = (
            503
            if any(
                d["tool"] in ("tool", "inference")
                for d in result["report"]["diagnostics"]
            )
            else 200
        )
        return JSONResponse(result, status)

    @app.post("/api/v1/project/validate")
    async def project_validate(payload: ProjectRequest):
        return await run_in_threadpool(
            service.validate_project,
            payload.files,
            payload.contracts,
            [r.model_dump() for r in payload.requirements],
            payload.evidence,
            payload.rendered_html,
            payload.attempts,
        )

    @app.post("/api/v1/repair/stream")
    async def repair_stream(payload: RepairRequest):
        async def events():
            task = asyncio.create_task(
                run_in_threadpool(
                    service.repair, payload.source_code, payload.max_attempts
                )
            )
            yield 'event: started\ndata: {"status":"running"}\n\n'
            try:
                while not task.done():
                    done, _ = await asyncio.wait({task}, timeout=5)
                    if not done:
                        yield ": keep-alive\n\n"
                try:
                    result = task.result()
                except BusyError as exc:
                    yield (
                        "event: error\ndata: "
                        + json.dumps({"status": 429, "detail": str(exc)})
                        + "\n\n"
                    )
                    return
                except Exception:
                    yield 'event: error\ndata: {"status":503,"detail":"Repair unavailable"}\n\n'
                    return
                yield "event: result\ndata: " + json.dumps(result) + "\n\n"
            finally:
                # Threads cannot be cancelled safely; service capacity remains held
                # until bounded work finishes, even when the caller disconnects.
                if not task.done():
                    task.add_done_callback(
                        lambda finished: finished.exception()
                        if not finished.cancelled()
                        else None
                    )

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # Include auth in OpenAPI without storing any token in the schema.
    original_openapi = app.openapi

    def openapi():
        schema = original_openapi()
        schema.setdefault("components", {}).setdefault("securitySchemes", {})[
            "BearerAuth"
        ] = {"type": "http", "scheme": "bearer"}
        for path in (
            "/api/v1/sanitize",
            "/api/v1/repair",
            "/api/v1/repair/stream",
            "/api/v1/project/validate",
        ):
            schema["paths"][path]["post"]["security"] = [{"BearerAuth": []}]
        return schema

    app.openapi = openapi
    return app
