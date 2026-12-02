"""Sequential real local-gateway workloads; persist results after each case.

Model code executes only if its AST exactly matches a trusted reference fixture
(disregarding docstrings/locations). This is a constrained test, not a general sandbox.
"""

import ast
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
from code_sanitizer.inference.local import LocalClient  # noqa: E402
from code_sanitizer.repair import repair  # noqa: E402

CASES = [
    (
        "missing_colon",
        "def double(x)\n    return x * 2\n",
        "def double(x):\n    return x * 2\n",
        "assert double(-3) == -6; assert double(0) == 0",
    ),
    (
        "unclosed_parenthesis",
        "def add(a, b):\n    return (a + b\n",
        "def add(a, b):\n    return a + b\n",
        "assert add(2, 3) == 5; assert add(-4, 4) == 0",
    ),
    (
        "indentation",
        "def square(x):\nreturn x * x\n",
        "def square(x):\n    return x * x\n",
        "assert square(-3) == 9; assert square(0) == 0",
    ),
    (
        "undefined_name",
        'def greet(name):\n    return "Hello " + nmae\n',
        'def greet(name):\n    return "Hello " + name\n',
        'assert greet("World") == "Hello World"',
    ),
    (
        "list_missing_commas",
        "def numbers():\n    return [1 2 3]\n",
        "def numbers():\n    return [1, 2, 3]\n",
        "assert numbers() == [1, 2, 3]",
    ),
    (
        "unused_import",
        "import math\ndef increment(x):\n    return x + 1\n",
        "def increment(x):\n    return x + 1\n",
        "assert increment(-1) == 0; assert increment(10) == 11",
    ),
]


class RemoveDocstrings(ast.NodeTransformer):
    def visit_Module(self, node):
        return self.clean(node)

    def visit_FunctionDef(self, node):
        return self.clean(node)

    def clean(self, node):
        self.generic_visit(node)
        if (
            node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)
        ):
            node.body.pop(0)
        return node


def fingerprint(code):
    return ast.dump(RemoveDocstrings().visit(ast.parse(code)), include_attributes=False)


def main():
    client = LocalClient()
    target = ROOT / "docs/evidence/live_workloads.json"
    data = {"timestamp_utc": datetime.now(timezone.utc).isoformat(), "cases": []}
    fast = repair("```python\ndef double(x):\n    return x * 2\n```", client)
    assert fast.final.accepted and client.requests == 0
    data["deterministic_fast_path"] = {
        "accepted": True,
        "inference_calls": 0,
        "duration_ms": fast.final.duration_ms,
    }
    failed = False
    for name, broken, expected, assertions in CASES:
        started = perf_counter()
        usage_start = len(client.usage)
        result = repair(broken, client, max_attempts=1)
        equivalent = result.final.accepted and fingerprint(
            result.final.code
        ) == fingerprint(expected)
        behavioral_pass = False
        if equivalent:
            # No arbitrary model program: AST has just been checked against trusted code.
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "fixture.py"
                path.write_text(
                    result.final.code + "\n" + assertions + "\n", encoding="utf-8"
                )
                run = subprocess.run(
                    [sys.executable, "-I", str(path)],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                behavioral_pass = run.returncode == 0
        ok = equivalent and behavioral_pass and result.inference_calls == 1
        failed |= not ok
        row = {
            "name": name,
            "passed": ok,
            "accepted": result.final.accepted,
            "reference_ast_equal": equivalent,
            "behavioral_assertions_passed": behavioral_pass,
            "inference_calls": result.inference_calls,
            "model": client.model,
            "usage": client.usage[usage_start:],
            "duration_ms": round((perf_counter() - started) * 1000, 3),
            "report": result.final.to_dict(),
        }
        data["cases"].append(row)
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(
            json.dumps(
                {
                    key: row[key]
                    for key in ("name", "passed", "accepted", "usage", "duration_ms")
                }
            ),
            flush=True,
        )
        if any(d.tool == "inference" for d in result.final.diagnostics):
            break  # hardware/connection failure: don't submit the rest of the workload
    data["passed"] = not failed and len(data["cases"]) == len(CASES)
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return 0 if data["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
