import io
from urllib.error import HTTPError
import pytest
from code_sanitizer.assessment import assess_attempts, inference_issue
from code_sanitizer.inference.local import LocalClient


@pytest.mark.parametrize(
    "status,code",
    [
        (429, "GATEWAY_BUSY"),
        (503, "GATEWAY_UNAVAILABLE"),
        (504, "GATEWAY_TIMEOUT"),
        (401, "GATEWAY_AUTH"),
        (400, "GATEWAY_REQUEST_REJECTED"),
    ],
)
def test_gateway_failures_never_recommend_model(status, code):
    issue = inference_issue(HTTPError("local", status, "error", {}, None))
    assert issue["code"] == code and not issue["model_upgrade"]


def test_budget_is_configuration():
    assert (
        inference_issue(RuntimeError("Generation incomplete: finish_reason='length'"))[
            "category"
        ]
        == "configuration"
    )


def history():
    return [
        dict(
            spec_sha256="s",
            contract_sha256="c",
            validator_sha256="v",
            generation_config_sha256="g",
            model="m",
            finish_reason="stop",
            failures=["edit"],
        )
        for _ in range(3)
    ]


def test_model_candidate_requires_comparable_repeated_failures():
    args = dict(coverage_complete=True, tools_ready=True, graph_valid=True)
    assert assess_attempts(history(), **args)["recommend_model_upgrade"]
    h = history()
    h[-1]["model"] = "other"
    assert not assess_attempts(h, **args)["recommend_model_upgrade"]
    assert not assess_attempts(
        history(), coverage_complete=False, tools_ready=True, graph_valid=True
    )["recommend_model_upgrade"]
    h = history()
    h[-1]["inference_issue"] = {"code": "GATEWAY_TIMEOUT"}
    assert not assess_attempts(h, **args)["recommend_model_upgrade"]


def test_telemetry_retains_failed_finish_and_usage(monkeypatch):
    client = LocalClient(stream=True, thinking=False)

    def respond(request, **kw):
        if request.data is None:
            return io.BytesIO(b'{"data":[{"id":"loaded"}]}')
        return io.BytesIO(
            b'data: {"choices":[{"delta":{"content":"partial"},"finish_reason":"length"}],"usage":{"completion_tokens":9}}\n\ndata: [DONE]\n\n'
        )

    monkeypatch.setattr(client.opener, "open", respond)
    with pytest.raises(RuntimeError):
        client.generate("code")
    event = client.events[-1]
    assert event["issue"]["code"] == "OUTPUT_BUDGET_EXHAUSTED"
    assert (
        event["finish_reason"] == "length" and event["usage"]["completion_tokens"] == 9
    )
    assert event["http_attempts"] == 2 and event["first_content_ms"] >= 0
    assert "code" not in event and event["prompt_sha256"]
