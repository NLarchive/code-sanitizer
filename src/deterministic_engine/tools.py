"""Tool invocations never use a shell or a submitted filesystem path."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile

from ..schemas import Diagnostic


class ToolError(RuntimeError):
    pass


def run(args: list[str], source: str, timeout: float):
    limit = 2 * 1024 * 1024
    try:
        # Spool child output to disk: do not accumulate arbitrarily large diagnostics
        # in the host process. Per-tool timeout still bounds process lifetime.
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            result = subprocess.run(
                args,
                input=source.encode("utf-8"),
                stdout=stdout,
                stderr=stderr,
                timeout=timeout,
                check=False,
            )
            outputs = []
            for stream in (stdout, stderr):
                if stream.tell() > limit:
                    raise ToolError("Tool output exceeds 2 MiB")
                stream.seek(0)
                outputs.append(stream.read(limit + 1).decode("utf-8"))
            return subprocess.CompletedProcess(args, result.returncode, *outputs)
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        raise ToolError(f"Tool failed: {type(exc).__name__}") from exc


def inspect(code: str, timeout: float, mode: str = "parse"):
    worker = str(Path(__file__).with_name("ast_worker.py"))
    result = run(
        [sys.executable, "-I", worker],
        json.dumps({"code": code, "mode": mode}),
        timeout,
    )
    if result.returncode:
        raise ToolError("AST worker failed")
    try:
        data = json.loads(result.stdout)
        if not isinstance(data, dict) or type(data.get("ok")) is not bool:
            raise ValueError("missing worker status")
        if data["ok"]:
            if (
                not isinstance(data.get("fingerprint"), str)
                or len(data["fingerprint"]) != 64
            ):
                raise ValueError("missing worker fingerprint")
            if type(data.get("substantive")) is not bool or not isinstance(
                data.get("definitions"), dict
            ):
                raise ValueError("missing worker repair metadata")
            if any(
                not isinstance(k, str) or not isinstance(v, str)
                for k, v in data["definitions"].items()
            ):
                raise ValueError("invalid worker definitions")
        else:
            if any(
                not isinstance(data.get(key), str)
                for key in ("code", "message", "context")
            ):
                raise ValueError("missing worker diagnostics")
            if any(type(data.get(key)) is not int for key in ("line", "column")):
                raise ValueError("missing worker location")
        return data
    except (ValueError, TypeError) as exc:
        raise ToolError("AST worker returned invalid output") from exc


def ruff(code: str, timeout: float, action: str):
    args = [sys.executable, "-I", "-m", "ruff"]
    if action == "format":
        args += [
            "format",
            "--isolated",
            "--target-version",
            "py311",
            "--stdin-filename",
            "submitted.py",
            "-",
        ]
    else:
        args += ["check", "--isolated", "--target-version", "py311"]
        if action == "fix":
            # Only whitespace fixes; never remove imports (which may have side effects).
            args += [
                "--select",
                "W291,W292,W293",
                "--fix",
                "--fix-only",
                "--no-unsafe-fixes",
            ]
        else:
            args += [
                "--select",
                "E4,E7,E9,F",
                "--ignore-noqa",
                "--output-format",
                "json",
            ]
        args += ["--stdin-filename", "submitted.py", "-"]
    result = run(args, code, timeout)
    if result.returncode not in ((0, 1) if action == "check" else (0,)):
        raise ToolError(f"Ruff {action} failed: {result.stderr[:300]}")
    if action != "check":
        return result.stdout
    try:
        data = json.loads(result.stdout)
        if not isinstance(data, list) or (result.returncode == 1 and not data):
            raise ValueError("Ruff status/diagnostics mismatch")
        return [
            Diagnostic(
                "ruff",
                item["code"],
                item["message"],
                item["location"]["row"],
                item["location"]["column"],
            )
            for item in data
        ]
    except (ValueError, KeyError, TypeError) as exc:
        raise ToolError("Ruff returned invalid diagnostics") from exc
