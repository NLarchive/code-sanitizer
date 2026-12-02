"""Optional read-only project inventory for planning/review, not a correctness gate."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def extract_project_context(root, output_dir, *, tool_path=None, timeout=90):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("root must be a directory")
    output = Path(output_dir).resolve()
    if output == root:
        raise ValueError("Use a separate evidence directory, not the source root")
    if type(timeout) not in (int, float) or not 0 < timeout <= 180:
        raise ValueError("timeout must be in 0..180 seconds")
    configured = tool_path or os.environ.get("CODE_SANITIZER_SPEC_TOOL")
    output.mkdir(parents=True, exist_ok=True)

    def finish(result):
        (output / "extraction_result.json").write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8"
        )
        return result

    if not configured:
        return finish(
            {
                "status": "unavailable",
                "reason": "Set CODE_SANITIZER_SPEC_TOOL or pass tool_path",
                "tool": None,
                "root": str(root),
                "inference_calls": 0,
            }
        )
    tool = Path(configured).resolve()
    if not tool.is_file():
        return finish(
            {
                "status": "unavailable",
                "reason": "extract_project_spec tool not found",
                "tool": str(tool),
                "root": str(root),
                "inference_calls": 0,
            }
        )
    # Fresh run directory prevents stale outputs from turning a failed scan into success.
    run = output / ("run_" + str(time.time_ns()))
    run.mkdir()
    markdown, graph = run / "PROJECT_SPEC.md", run / "semantic_graph.json"
    command = [
        sys.executable,
        str(tool),
        "--root",
        str(root),
        "--output",
        str(markdown),
        "--graph-json",
        str(graph),
        "--include-parser-trust",
        "--exclude-tests",
        "--exclude-data",
    ]
    start = time.perf_counter()
    try:
        with (run / "extractor.log").open("wb") as log:
            process = subprocess.run(
                command,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            )
        if process.returncode != 0 or not graph.is_file() or not markdown.is_file():
            return finish(
                {
                    "status": "failed",
                    "reason": "Extractor failed or omitted outputs",
                    "exit_code": process.returncode,
                    "log": str(run / "extractor.log"),
                    "inference_calls": 0,
                }
            )
        if graph.stat().st_size > 16 * 1024 * 1024:
            return finish(
                {
                    "status": "failed",
                    "reason": "Graph exceeds 16 MiB read limit",
                    "inference_calls": 0,
                }
            )
        data = json.loads(graph.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object graph")
        if not all(isinstance(data.get(k), list) for k in ("nodes", "edges")):
            raise ValueError("Graph nodes and edges must be arrays")
        result = {
            "status": "completed",
            "root": str(root),
            "tool": str(tool),
            "command": command,
            "duration_ms": round((time.perf_counter() - start) * 1000, 3),
            "inference_calls": 0,
            "purpose": "structural context only; not execution, correctness or feature-parity proof",
            "markdown": str(markdown),
            "graph": str(graph),
            "node_count": len(data.get("nodes", [])),
            "edge_count": len(data.get("edges", [])),
            "output_sha256": {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (markdown, graph)
            },
        }
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        result = {"status": "failed", "reason": str(exc), "inference_calls": 0}
    return finish(result)
