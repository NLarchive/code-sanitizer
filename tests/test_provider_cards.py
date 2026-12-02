import json
import io
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
from types import ModuleType
from urllib.error import HTTPError

import pytest

from code_sanitizer.inference import nvidia, openai_http
from code_sanitizer.inference.provider import repair_client
from code_sanitizer.inference.rate_limit import RequestBudget
from code_sanitizer.server.service import Service


def test_sqlite_quota_is_shared_across_processes(tmp_path):
    path = str(tmp_path / "quota.sqlite3")
    code = (
        "import sys; from code_sanitizer.inference.rate_limit import SQLiteRequestBudget; "
        "print(SQLiteRequestBudget(sys.argv[1], 'test', 40).reserve() is None)"
    )
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(
                lambda _: subprocess.check_output(
                    [sys.executable, "-c", code, path], timeout=15
                ).strip(),
                range(48),
            )
        )
    assert results.count(b"True") == 40
    assert results.count(b"False") == 8


def test_external_stream_requires_complete_response():
    data = b'data: {"choices":[{"delta":{"content":"x = 1"},"finish_reason":"stop"}]}\n'
    with pytest.raises(RuntimeError, match=r"without \[DONE\]"):
        openai_http.read_stream(io.BytesIO(data), float("inf"))
    parsed = openai_http.read_stream(io.BytesIO(data + b"data: [DONE]\n"), float("inf"))
    assert parsed["choices"][0]["message"]["content"] == "x = 1"


def test_bad_provider_configuration_only_blocks_inference(monkeypatch):
    monkeypatch.setenv("CODE_SANITIZER_INFERENCE_PROVIDER", "unknown-for-test")
    service = Service()
    valid = service.repair("x = 1\n")
    assert valid["report"]["accepted"]
    assert valid["report"]["inference_calls"] == 0
    invalid = service.repair("def f()\n    return 1\n")
    assert not invalid["report"]["accepted"]
    assert any(
        d["code"] == "PROVIDER_CONFIGURATION" for d in invalid["report"]["diagnostics"]
    )


def test_external_transport_rejects_plain_http():
    with pytest.raises(ValueError, match="HTTPS"):
        openai_http.chat_completion(
            "http://example.invalid/v1/chat/completions",
            "synthetic",
            {},
            provider="other",
            budget=None,
            retry_limit=0,
            events=[],
        )


def test_registry_loads_new_provider_without_controller_changes(tmp_path, monkeypatch):
    adapter = ModuleType("example_adapter")

    class Client:
        def generate(self, prompt):
            return prompt

    def create(*, card_name):
        assert card_name == "example-model"
        return Client()

    adapter.create = create
    monkeypatch.setitem(sys.modules, adapter.__name__, adapter)
    registry = tmp_path / "providers.json"
    registry.write_text(
        json.dumps(
            {
                "default_provider": "example",
                "providers": {"example": "example_adapter:create"},
            }
        )
    )
    monkeypatch.setenv("CODE_SANITIZER_PROVIDER_REGISTRY", str(registry))
    monkeypatch.delenv("CODE_SANITIZER_INFERENCE_PROVIDER", raising=False)
    monkeypatch.setenv("CODE_SANITIZER_MODEL_CARD", "example-model")
    assert repair_client().generate("test") == "test"
    monkeypatch.setenv("CODE_SANITIZER_INFERENCE_PROVIDER", "example_adapter:create")
    with pytest.raises(ValueError, match="Available: example"):
        repair_client()


def test_loopback_factory_selects_configured_model(monkeypatch):
    monkeypatch.setenv("CODE_SANITIZER_INFERENCE_PROVIDER", "local")
    monkeypatch.setenv("CODE_SANITIZER_LOCAL_URL", "http://127.0.0.1:9000/v1")
    monkeypatch.setenv("CODE_SANITIZER_MODEL_CARD", "second")
    client = repair_client()
    assert client.base_url == "http://127.0.0.1:9000/v1"
    monkeypatch.setattr(
        client, "_request", lambda path: {"data": [{"id": "first"}, {"id": "second"}]}
    )

    def completion(payload):
        assert payload["model"] == "second"
        return {"choices": [{"finish_reason": "stop", "message": {"content": "x = 1"}}]}

    monkeypatch.setattr(client, "_stream_completion", completion)
    assert client.generate("test") == "x = 1"


def test_fifth_request_waits_until_window_opens():
    now = [0.0]
    waits = []
    budget = RequestBudget(
        4, clock=lambda: now[0], sleep=lambda delay: now.__setitem__(0, now[0] + delay)
    )
    for _ in range(4):
        budget.acquire(waits.append)
    assert waits == []
    budget.acquire(waits.append)
    assert waits == [60]


def test_card_selection_shared_budget_and_429_retry(monkeypatch):
    monkeypatch.setenv("CODE_SANITIZER_INFERENCE_PROVIDER", "nvidia")
    monkeypatch.setenv("CODE_SANITIZER_MODEL_CARD", "Mistral-Large-4")
    monkeypatch.setenv("NVIDIA_API_KEY", "fake-test-key")
    client = repair_client()
    assert client.budget.path == repair_client().budget.path
    assert client.budget.limit == 40
    monkeypatch.setattr(client, "budget", RequestBudget(4))
    delays = []
    monkeypatch.setattr(openai_http.time, "sleep", delays.append)

    class Opener:
        requests = []
        status = 200

        def open(self, request, timeout):
            self.requests.append(json.loads(request.data))
            if len(self.requests) == 1:
                raise HTTPError(
                    request.full_url, 429, "Limited", {"Retry-After": "3"}, None
                )
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            return (
                b'{"choices":[{"finish_reason":"stop","message":{"content":"x = 1"}}]}'
            )

    opener = Opener()
    monkeypatch.setattr(openai_http, "build_opener", lambda *args: opener)
    assert client.generate("synthetic", max_tokens=9000) == "x = 1"
    assert delays == [3]
    assert opener.requests[0] == opener.requests[1]
    assert opener.requests[0]["model"] == "mistralai/mistral-large-4-1t-a52b"
    assert opener.requests[0]["max_tokens"] == 4096
    assert any(event.get("reason") == "http_429" for event in client.events)


@pytest.mark.parametrize("name", ["../provider", "provider", "missing-card"])
def test_invalid_cards_fail_before_network(name):
    with pytest.raises(ValueError, match="card"):
        nvidia.NvidiaClient(name)
