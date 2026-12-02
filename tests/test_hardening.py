import hashlib
import io
import json
import subprocess
import sys

import pytest

from code_sanitizer import sanitize
from code_sanitizer.deterministic_engine import tools
from code_sanitizer.inference.local import LocalClient
from code_sanitizer.repair import repair
from code_sanitizer.schemas import Options


class Client:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    def generate(self, *args, **kwargs):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.mark.parametrize(
    "source",
    [
        "print(unknown)  # noqa: F821\n",
        "# ruff: noqa\nprint(unknown)\n",
        "# flake8: noqa\nprint(unknown)\n",
    ],
)
def test_submitted_comments_cannot_disable_enforcement(source):
    result = sanitize(source)
    assert not result.accepted
    assert "F821" in {d.code for d in result.diagnostics}


@pytest.mark.parametrize("answer", ["# all erased\n", "pass\n", '"""only docs"""\n'])
def test_empty_model_repair_rejected(answer):
    source = "def double(x)\n    return x * 2\n"
    result = repair(source, Client(answer))
    assert not result.final.accepted
    assert result.final.code == source
    assert result.final.diagnostics[0].code == "EMPTY_REPAIR"
    assert result.initial.inference_calls == 0


@pytest.mark.parametrize(
    "answer",
    [
        "x = 1\n",
        "def double(value):\n    return value * 2\n",
        "async def double(x) -> int:\n    return x * 2\n",
        "def double(x):\n    return x * 2\n",
    ],
)
def test_lint_repair_cannot_erase_or_change_interface(answer):
    source = "def double(x) -> int:\n    return xx * 2\n"
    result = repair(source, Client(answer))
    assert not result.final.accepted
    assert result.final.diagnostics[0].code == "INTERFACE_CHANGED"
    assert result.final.code == source


def test_repair_has_correct_original_provenance():
    source = "def double(x)\n    return x * 2\n"
    result = repair(source, Client("def double(x):\n    return x * 2\n"))
    assert result.final.accepted and result.final.changed
    assert result.final.input_sha256 == hashlib.sha256(source.encode()).hexdigest()
    assert (
        result.final.output_sha256
        == hashlib.sha256(result.final.code.encode()).hexdigest()
    )
    assert result.final.inference_calls == 1
    assert result.initial.inference_calls == 0


def test_gateway_error_returns_rejection_with_original_source():
    source = "if broken"
    result = repair(source, Client(OSError("connection failed")))
    assert not result.final.accepted and result.final.code == source
    assert result.final.diagnostics[-1].tool == "inference"
    assert result.final.inference_calls == 1


@pytest.mark.parametrize(
    "payload", ["[]", "{}", '{"ok": true}', '{"ok": "yes"}', '{"ok": false}']
)
def test_malformed_ast_worker_output_fails_closed(monkeypatch, payload):
    monkeypatch.setattr(
        tools, "run", lambda *a: subprocess.CompletedProcess([], 0, payload, "")
    )
    result = sanitize("x = 1")
    assert not result.accepted and result.diagnostics[0].tool == "tool"


def test_ruff_nonzero_empty_diagnostics_is_tool_failure(monkeypatch):
    monkeypatch.setattr(
        tools, "run", lambda *a: subprocess.CompletedProcess([], 1, "[]", "")
    )
    with pytest.raises(tools.ToolError):
        tools.ruff("x=1", 1, "check")


def test_tool_output_bound():
    with pytest.raises(tools.ToolError, match="exceeds"):
        tools.run([sys.executable, "-I", "-c", 'print("x" * 2097153)'], "", 10)


@pytest.mark.parametrize(
    "options",
    [
        {"max_bytes": True},
        {"max_bytes": 1.5},
        {"tool_timeout": float("nan")},
        {"tool_timeout": "5"},
        {"format_code": "false"},
    ],
)
def test_invalid_options(options):
    with pytest.raises(ValueError):
        Options(**options)


@pytest.mark.parametrize("value", [True, 1.5, "2"])
def test_invalid_attempts(value):
    with pytest.raises(ValueError):
        repair("x=1", Client("unused"), max_attempts=value)
    with pytest.raises(ValueError):
        LocalClient(attempts=value)


@pytest.mark.parametrize("payload", [b"[]", b"null", b"garbage", b"\xff"])
def test_bad_gateway_json_is_clear_failure(monkeypatch, payload):
    client = LocalClient()
    monkeypatch.setattr(client.opener, "open", lambda *a, **k: io.BytesIO(payload))
    with pytest.raises(RuntimeError):
        client._request("/models")


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"choices": []},
        {"choices": [None]},
        {"choices": [{"finish_reason": "tool_calls", "message": {"content": "x=1"}}]},
        {"choices": [{"finish_reason": "stop", "message": None}]},
    ],
)
def test_bad_completion_fails_cleanly(monkeypatch, response):
    client = LocalClient()
    monkeypatch.setattr(
        client,
        "_request",
        lambda path, payload=None: {"data": [{"id": "loaded"}]}
        if payload is None
        else response,
    )
    with pytest.raises(RuntimeError):
        client.generate("test")


def test_cli_rejection_is_json_no_traceback():
    result = subprocess.run(
        [sys.executable, "-m", "code_sanitizer", "sanitize", "-"],
        input="print(unknown) # noqa\n",
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 1 and not result.stderr
    assert not json.loads(result.stdout)["accepted"]


def test_interface_protection_survives_multiple_attempts():
    class SequenceClient:
        def __init__(self):
            self.answers = iter(["print(unknown)\n", "x=1\n"])

        def generate(self, *args, **kwargs):
            return next(self.answers)

    source = "def double(x):\n    return xx * 2\n"
    result = repair(source, SequenceClient(), max_attempts=2)
    assert not result.final.accepted
    assert result.final.diagnostics[0].code == "INTERFACE_CHANGED"


def test_submitted_configuration_does_not_change_rules(tmp_path, monkeypatch):
    (tmp_path / "ruff.toml").write_text('lint.ignore = ["F821"]\n')
    monkeypatch.chdir(tmp_path)
    result = sanitize("print(unknown)\n")
    assert not result.accepted and result.diagnostics[0].code == "F821"


def test_oversized_python_api_input_not_echoed():
    report = sanitize("x" * 1000, Options(max_bytes=50))
    assert not report.accepted and report.code == ""


def test_formatter_expansion_cannot_exceed_input_limit(monkeypatch):
    from code_sanitizer.workflow import step_07_format_source__ruff

    monkeypatch.setattr(step_07_format_source__ruff, "ruff", lambda *a: "x = 1\n" * 100)
    source = "x=1\n"
    report = sanitize(source, Options(max_bytes=50))
    assert not report.accepted and report.code == source
    assert report.diagnostics[-1].code == "SIZE"
