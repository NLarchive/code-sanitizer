import json

import pytest

from code_sanitizer.deterministic_engine.project_context import extract_project_context


def fake_tool(tmp_path, body):
    tool = tmp_path / "extractor.py"
    tool.write_text(
        "import sys, json\nfrom pathlib import Path\n"
        "args=sys.argv\n"
        "output=Path(args[args.index('--output')+1])\n"
        "graph=Path(args[args.index('--graph-json')+1])\n" + body,
        encoding="utf-8",
    )
    return tool


def test_inventory_is_read_only_and_zero_inference(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    source = root / "module.py"
    source.write_text("value=1\n")
    tool = fake_tool(
        tmp_path,
        "output.write_text('# Inventory')\ngraph.write_text(json.dumps({'nodes':[{}], 'edges':[]}))\n",
    )
    result = extract_project_context(root, tmp_path / "evidence", tool_path=tool)
    assert result["status"] == "completed"
    assert result["node_count"] == 1
    assert result["inference_calls"] == 0
    assert source.read_text() == "value=1\n"
    assert len(result["output_sha256"]) == 2
    assert "--include-parser-trust" in result["command"]


@pytest.mark.parametrize(
    "body",
    [
        "sys.exit(2)\n",
        "output.write_text('ok')\ngraph.write_text('[]')\n",
        "output.write_text('ok')\ngraph.write_text('{bad')\n",
        "output.write_text('ok')\ngraph.write_text('{}')\n",
    ],
)
def test_failures_persist_and_never_accept_stale_outputs(tmp_path, body):
    root = tmp_path / "source"
    root.mkdir()
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / "PROJECT_SPEC.md").write_text("old")
    (evidence / "semantic_graph.json").write_text('{"nodes":[],"edges":[]}')
    result = extract_project_context(
        root, evidence, tool_path=fake_tool(tmp_path, body)
    )
    assert result["status"] == "failed"
    assert json.loads((evidence / "extraction_result.json").read_text()) == result


def test_missing_tool_and_timeout(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    assert (
        extract_project_context(
            root, tmp_path / "missing", tool_path=tmp_path / "absent.py"
        )["status"]
        == "unavailable"
    )
    result = extract_project_context(
        root,
        tmp_path / "slow",
        tool_path=fake_tool(tmp_path, "import time\ntime.sleep(2)\n"),
        timeout=0.05,
    )
    assert result["status"] == "failed"


def test_reject_source_root_as_output(tmp_path):
    with pytest.raises(ValueError, match="separate evidence"):
        extract_project_context(tmp_path, tmp_path)


def test_unconfigured_tool_is_unavailable(tmp_path, monkeypatch):
    monkeypatch.delenv("CODE_SANITIZER_SPEC_TOOL", raising=False)
    root = tmp_path / "src"
    root.mkdir()
    result = extract_project_context(root, tmp_path / "evidence")
    assert result["status"] == "unavailable"
    assert result["tool"] is None
    assert result["inference_calls"] == 0
