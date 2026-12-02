import io
import json
import pytest
from code_sanitizer.inference.local import LocalClient


def client_for(monkeypatch, data):
    client = LocalClient(stream=True)

    def open_request(request, **kwargs):
        if request.data is None:
            return io.BytesIO(b'{"data":[{"id":"loaded"}]}')
        assert json.loads(request.data)["stream"] is True
        return io.BytesIO(data)

    monkeypatch.setattr(client.opener, "open", open_request)
    return client


def test_stream_content_finish_and_usage(monkeypatch):
    data = (
        b'data: {"choices":[{"index":0,"delta":{"reasoning_content":"ignored"}}]}\n\n'
    )
    data += b'data: {"choices":[{"index":0,"delta":{"content":"x = 1"}}]}\n\n'
    data += b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":{"total_tokens":12}}\n\n'
    data += b"data: [DONE]\n\n"
    client = client_for(monkeypatch, data)
    assert client.generate("code") == "x = 1"
    assert client.usage == [{"total_tokens": 12}]


@pytest.mark.parametrize(
    "data",
    [
        b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n',
        b"data: nope\n\n",
        b'data: {"choices":[{"delta":{"content":"partial"},"finish_reason":"length"}]}\n\ndata: [DONE]\n\n',
        b'data: {"choices":[{"delta":{"tool_calls":[{}]}}]}\n\ndata: [DONE]\n\n',
    ],
)
def test_broken_streams_rejected(monkeypatch, data):
    with pytest.raises(RuntimeError):
        client_for(monkeypatch, data).generate("code")


def test_thinking_option_forwarded(monkeypatch):
    client = LocalClient(stream=True, thinking=False)

    def open_request(request, **kwargs):
        if request.data is None:
            return io.BytesIO(b'{"data":[{"id":"loaded"}]}')
        assert json.loads(request.data)["chat_template_kwargs"] == {
            "enable_thinking": False
        }
        return io.BytesIO(
            b'data: {"choices":[{"delta":{"content":"x=1"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        )

    monkeypatch.setattr(client.opener, "open", open_request)
    assert client.generate("code") == "x=1"


def test_rest_repair_stream():
    from fastapi.testclient import TestClient
    from code_sanitizer.server.app import create_app

    token = "a" * 32
    with TestClient(create_app(token=token), base_url="http://127.0.0.1") as client:
        response = client.post(
            "/api/v1/repair/stream",
            json={"source_code": "x=1", "max_attempts": 0},
            headers={"Authorization": "Bearer " + token},
        )
        assert response.status_code == 200
        assert "event: started" in response.text
        result = response.text.split("event: result\ndata: ")[1].strip()
        assert json.loads(result)["report"]["accepted"] is True
        assert (
            client.post(
                "/api/v1/repair/stream", json={"source_code": "x=1"}
            ).status_code
            == 401
        )
