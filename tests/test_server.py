import json
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient
from code_sanitizer.server.app import create_app, MAX_BODY_BYTES
from code_sanitizer.server.service import Service

TOKEN = "test-token-" + "x" * 40


class FakeClient:
    model = "fake"
    usage = []

    def generate(self, *a, **k):
        return "def double(x):\n    return x * 2\n"


@pytest.fixture
def api():
    with TestClient(
        create_app(TOKEN, Service(FakeClient)), base_url="http://127.0.0.1"
    ) as client:
        client.headers["Authorization"] = "Bearer " + TOKEN
        yield client


def test_health_schema(api):
    assert api.get("/health").json()["inference_readiness_checked"] is False
    paths = api.get("/openapi.json").json()["paths"]
    assert "/api/v1/sanitize" in paths and "/api/v1/repair" in paths
    assert paths["/api/v1/repair"]["post"]["security"] == [{"BearerAuth": []}]


def test_auth(api):
    assert (
        api.post(
            "/api/v1/sanitize",
            json={"source_code": "x=1"},
            headers={"Authorization": "bad"},
        ).status_code
        == 401
    )


def test_origin_and_host(api):
    assert (
        api.post(
            "/api/v1/sanitize",
            json={"source_code": "x=1"},
            headers={"Origin": "https://evil.example"},
        ).status_code
        == 403
    )
    assert api.get("/health", headers={"Host": "evil.example"}).status_code == 400


@pytest.mark.parametrize(
    "source,accepted",
    [
        ("x=1", True),
        ("```python\nx=1\n```", True),
        ("if broken", False),
        ("print(unknown) # noqa", False),
    ],
)
def test_sanitize(api, source, accepted):
    response = api.post("/api/v1/sanitize", json={"source_code": source})
    assert response.status_code == 200
    report = response.json()
    assert report["accepted"] == accepted and report["inference_calls"] == 0
    assert len(report["steps"]) == 10 and report["sandbox_required"] is True


def test_repair(api):
    response = api.post(
        "/api/v1/repair", json={"source_code": "def double(x)\n    return x * 2\n"}
    )
    assert response.status_code == 200
    assert response.json()["report"]["accepted"]
    assert response.json()["report"]["inference_calls"] == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"source_code": None},
        {"source_code": 123},
        {"source_code": "\ud800"},
        {"source_code": "x=1", "base_url": "http://evil"},
        {"source_code": "x=1", "max_attempts": True},
        {"source_code": "x=1", "max_attempts": 1.5},
        {"source_code": "x=1", "max_attempts": 4},
    ],
)
def test_strict_validation(api, payload):
    assert (
        api.post(
            "/api/v1/repair",
            content=json.dumps(payload),
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )


def test_body_limits_and_encoding(api):
    assert (
        api.post(
            "/api/v1/sanitize",
            content=b"x" * (MAX_BODY_BYTES + 1),
            headers={"Content-Type": "application/json"},
        ).status_code
        == 413
    )
    assert (
        api.post(
            "/api/v1/sanitize",
            content=b"\xff",
            headers={"Content-Type": "application/json"},
        ).status_code
        == 400
    )
    assert (
        api.post(
            "/api/v1/sanitize", content="{}", headers={"Content-Type": "text/plain"}
        ).status_code
        == 415
    )
    assert (
        api.post(
            "/api/v1/sanitize",
            content="{",
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )


def test_chunked_body_limit(api):
    def chunks():
        yield b"x" * MAX_BODY_BYTES
        yield b"x"

    assert (
        api.post(
            "/api/v1/sanitize",
            content=chunks(),
            headers={"Content-Type": "application/json"},
        ).status_code
        == 413
    )


def test_busy_and_slot_release():
    service = Service(FakeClient)
    with TestClient(
        create_app(TOKEN, service),
        base_url="http://127.0.0.1",
        headers={"Authorization": "Bearer " + TOKEN},
    ) as api:
        service.repair_capacity.acquire()
        try:
            assert (
                api.post("/api/v1/repair", json={"source_code": "x=1"}).status_code
                == 429
            )
        finally:
            service.repair_capacity.release()
        assert (
            api.post("/api/v1/repair", json={"source_code": "x=1"}).json()["report"][
                "inference_calls"
            ]
            == 0
        )


def test_gateway_failure_is_503():
    class Broken:
        def generate(self, *a, **k):
            raise OSError("gateway unavailable")

    with TestClient(
        create_app(TOKEN, Service(Broken)),
        base_url="http://127.0.0.1",
        headers={"Authorization": "Bearer " + TOKEN},
    ) as api:
        response = api.post("/api/v1/repair", json={"source_code": "if broken"})
        assert response.status_code == 503
        assert response.json()["report"]["accepted"] is False


def test_token_required_on_start():
    with pytest.raises(ValueError):
        create_app("")


def test_excessive_json_nesting(api):
    response = api.post(
        "/api/v1/sanitize",
        content="[" * 2000 + "]" * 2000,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400


def test_excessive_integer_digits_rejected(api):
    response = api.post(
        "/api/v1/repair",
        content='{"max_attempts":' + "9" * 10000 + "}",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
