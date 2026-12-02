import io
import json
from urllib.error import HTTPError
import pytest
from code_sanitizer.inference import local


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/v1",
        "http://192.168.0.1/v1",
        "http://user:pass@localhost/v1",
    ],
)
def test_only_loopback_allowed(url):
    with pytest.raises(ValueError):
        local.LocalClient(url)


@pytest.mark.parametrize("status,expected", [(503, 4), (429, 4), (400, 1), (302, 1)])
def test_bounded_cooperative_retries(monkeypatch, status, expected):
    client = local.LocalClient()
    calls, sleeps = [], []

    def failure(*a, **k):
        calls.append(1)
        raise HTTPError("local", status, "error", {}, None)

    monkeypatch.setattr(client.opener, "open", failure)
    monkeypatch.setattr(local.time, "sleep", sleeps.append)
    with pytest.raises(HTTPError):
        client._request("/models")
    assert len(calls) == expected
    assert sleeps == [4] * (expected - 1)


def test_discovery_generation_and_usage(monkeypatch):
    client = local.LocalClient()
    sent = []

    def respond(request, **kwargs):
        sent.append(request)
        data = (
            {"data": [{"id": "loaded"}]}
            if request.data is None
            else {
                "choices": [{"finish_reason": "stop", "message": {"content": "x = 1"}}],
                "usage": {"total_tokens": 20},
            }
        )
        return io.BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(client.opener, "open", respond)
    assert client.generate("code") == "x = 1"
    assert json.loads(sent[1].data)["model"] == "loaded"
    assert client.usage == [{"total_tokens": 20}]


def test_serialized_across_clients(monkeypatch):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    clients = [local.LocalClient(), local.LocalClient()]
    lock = threading.Lock()
    active = peak = 0

    def respond(*args, **kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.01)
        with lock:
            active -= 1
        return io.BytesIO(b"{}")

    for client in clients:
        monkeypatch.setattr(client.opener, "open", respond)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: clients[i % 2]._request("/models"), range(8)))
    assert peak == 1


@pytest.mark.parametrize(
    "choice",
    [
        {"finish_reason": "length", "message": {"content": "partial"}},
        {"finish_reason": "stop", "message": {"content": ""}},
    ],
)
def test_reject_truncated_or_empty_generation(monkeypatch, choice):
    client = local.LocalClient()
    monkeypatch.setattr(
        client,
        "_request",
        lambda path, payload=None: {"data": [{"id": "loaded"}]}
        if payload is None
        else {"choices": [choice]},
    )
    with pytest.raises(RuntimeError):
        client.generate("test")


def test_redirects_are_not_followed():
    assert (
        local.NoRedirect().redirect_request(
            None, None, 302, "", {}, "http://example.com"
        )
        is None
    )
