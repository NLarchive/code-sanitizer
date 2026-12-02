import ast
import json
import subprocess
import sys

import pytest
from code_sanitizer import sanitize
from code_sanitizer.schemas import Options
from code_sanitizer.workflow import step_07_format_source__ruff as format_step
from code_sanitizer.deterministic_engine import tools


@pytest.mark.parametrize(
    "source",
    [
        "def add(a,b):\n return a+b\n",
        'path = r"C:\\new\\test"\n',
        'text = """example\n```python\nif missing colon\n```\n"""\n',
        'message = "Hola, ä¸–ç•Œ"\n',
        '# coding: utf-8\nvalue = "\\n"\n',
        "import os\nprint(os.name)\n",
    ],
)
def test_preserve_ast_and_idempotence(source):
    report = sanitize(source)
    assert report.accepted, report.to_dict()
    assert ast.dump(ast.parse(source)) == ast.dump(ast.parse(report.code))
    again = sanitize(report.code)
    assert again.accepted and not again.changed
    assert report.inference_calls == 0
    assert [s.number for s in report.steps] == list(range(1, 11))


def test_wrapper_and_bom():
    report = sanitize("\ufeff```python\nvalue=1\n```")
    assert report.accepted
    assert report.transformations[:2] == ["remove_utf8_bom", "unwrap_markdown_fence"]
    assert report.code == "value = 1\n"


@pytest.mark.parametrize(
    "source",
    [
        "if True\n    pass\n",
        'text = """unfinished',
        "for item in collection.\n",
        "print('a')\\nprint('b')",
        "```python\nx = 1\n```\nExplanation",
        "x = 1\x00",
        "return 1",
        "break",
        "await foo()",
    ],
)
def test_ambiguous_code_is_rejected_not_guessed(source):
    report = sanitize(source)
    assert not report.accepted
    assert report.code == source
    assert report.diagnostics[0].tool in ("ast", "compile")
    assert any(s.status == "skipped" for s in report.steps)


def test_undefined_name_and_unused_import_are_reported():
    report = sanitize("import os\nprint(missing)\n")
    assert not report.accepted
    assert {d.code for d in report.diagnostics} == {"F401", "F821"}
    assert "import os" in report.code  # no removal of possible import side effects


@pytest.mark.parametrize("source", ["", "  ", "x" * 100, "\ud800", None])
def test_input_rejected_before_tools(monkeypatch, source):
    def forbidden(*a, **k):
        raise AssertionError("Tool must not be invoked")

    monkeypatch.setattr(tools, "run", forbidden)
    report = sanitize(source, Options(max_bytes=50))
    assert not report.accepted
    assert report.diagnostics[0].tool == "input"


def test_no_execution(tmp_path):
    marker = tmp_path / "executed"
    source = f'from pathlib import Path\nPath({str(marker)!r}).write_text("bad")\n'
    assert sanitize(source).accepted
    assert not marker.exists()


def test_formatter_ast_change_rolls_back(monkeypatch):
    monkeypatch.setattr(format_step, "ruff", lambda *a: "value = 999\n")
    source = "value = 1\n"
    result = sanitize(source)
    assert not result.accepted and result.code == source
    assert result.diagnostics[-1].code == "AST_CHANGED"


def test_missing_tool_fails_closed(monkeypatch):
    monkeypatch.setattr(
        tools, "run", lambda *a: subprocess.CompletedProcess([], 2, "", "missing")
    )
    report = sanitize("x = 1")
    assert not report.accepted and report.diagnostics[0].code == "UNAVAILABLE"


def test_timeout_fails_closed(monkeypatch):
    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("worker", 1)

    monkeypatch.setattr(tools.subprocess, "run", timeout)
    report = sanitize("x = 1")
    assert not report.accepted and report.diagnostics[0].code == "UNAVAILABLE"


def test_cli_json_and_exit_codes():
    for source, expected in [("x=1", 0), ("if broken", 1)]:
        result = subprocess.run(
            [sys.executable, "-m", "code_sanitizer", "sanitize", "-"],
            input=source,
            text=True,
            capture_output=True,
            timeout=20,
        )
        assert result.returncode == expected, result.stderr
        assert json.loads(result.stdout)["accepted"] == (expected == 0)


def test_no_legacy_imports():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            'import sys, code_sanitizer; assert "inference" not in sys.modules; assert "settings" not in sys.modules',
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr


def test_no_format_preserves_exact_valid_source():
    source = "value=1  # deliberate layout\n"
    result = sanitize(source, Options(format_code=False, fix_whitespace=False))
    assert result.accepted and result.code == source and not result.changed


def test_deep_nesting_rejected():
    result = sanitize("x = " + "(" * 500 + "1" + ")" * 500)
    assert not result.accepted
    assert result.diagnostics[0].tool == "ast"


def test_multibyte_size_limit():
    result = sanitize("# " + "界" * 20, Options(max_bytes=50))
    assert not result.accepted and result.diagnostics[0].tool == "input"
