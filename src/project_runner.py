"""Preflight a small Python project and run its unittest suite in Podman."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile
from threading import Thread
from uuid import uuid4

from .workflow.runner import sanitize


BOOTSTRAP = """
from pathlib import Path
import sys
import unittest

root = Path('/work')
for name, source in sources.items():
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding='utf-8')
sys.path.insert(0, str(root))
suite = unittest.defaultTestLoader.discover(str(root / 'tests'))
if not suite.countTestCases():
    raise SystemExit('No unittest tests discovered')
raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
"""


def run_project(root, *, podman=("podman",), timeout=20):
    if type(timeout) is not int or not 1 <= timeout <= 60:
        raise ValueError("timeout must be an integer in 1..60")
    root = Path(root).resolve(strict=True)
    sources = {}
    total = 0
    paths = sorted(root.glob("*.py")) + sorted((root / "tests").glob("test_*.py"))
    if (
        not paths
        or len(paths) > 32
        or not any(p.parent == root / "tests" for p in paths)
    ):
        raise ValueError("Supply up to 32 Python files, including tests/test_*.py")
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("Source paths must stay in the project")
        with path.open("rb") as stream:
            raw = stream.read(262145)
        total += len(raw)
        if total > 262144:
            raise ValueError("Project exceeds 256 KiB")
        name = path.relative_to(root).as_posix()
        report = sanitize(raw.decode("utf-8"))
        if not report.accepted:
            return {
                "status": "preflight_failed",
                "file": name,
                "report": report.to_dict(),
            }
        sources[name] = report.code

    name = "code-sanitizer-" + uuid4().hex
    command = [
        *podman,
        "run",
        "--rm",
        "-i",
        "--pull=never",
        "--name=" + name,
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--memory=128m",
        "--memory-swap=128m",
        "--pids-limit=16",
        "--cpus=1",
        f"--timeout={timeout}",
        "--ulimit=fsize=262144:262144",
        "--log-driver=none",
        "--tmpfs=/work:rw,noexec,nosuid,nodev,size=4m,mode=1777",
        "docker.io/library/python:3.12-slim",
        "python",
        "-I",
        "-B",
        "-",
    ]
    payload = ("sources = " + repr(sources) + "\n" + BOOTSTRAP).encode()
    try:
        chunks = []
        with tempfile.TemporaryFile() as stdin:
            stdin.write(payload)
            stdin.seek(0)
            with subprocess.Popen(
                command, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
            ) as process:

                def collect():
                    with process.stdout as stream:
                        chunks.append(stream.read(65537))

                reader = Thread(target=collect, daemon=True)
                reader.start()
                try:
                    exit_code = process.wait(timeout=timeout + 10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    raise
                finally:
                    reader.join(timeout=2)
        log = chunks[0] if chunks else b""
        return {
            "status": "passed"
            if exit_code == 0 and chunks and len(log) <= 65536
            else "failed",
            "exit_code": exit_code,
            "output": log[:65536].decode(errors="replace"),
            "output_truncated": len(log) > 65536,
        }
    except subprocess.TimeoutExpired:
        subprocess.run(
            [*podman, "rm", "-f", name], capture_output=True, timeout=10, check=False
        )
        return {"status": "timeout"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("--wsl-distro")
    parser.add_argument("--timeout", type=int, default=20)
    args = parser.parse_args()
    podman = (
        ("wsl", "-d", args.wsl_distro, "--", "podman")
        if args.wsl_distro
        else ("podman",)
    )
    try:
        result = run_project(args.root, podman=podman, timeout=args.timeout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        result = {"status": "unavailable", "error": str(exc)}
    print(json.dumps(result))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
