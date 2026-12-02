"""Optional bounded type checking; missing tool is never a successful check."""

import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path


def typecheck(files, timeout=30):
    if importlib.util.find_spec("mypy") is None:
        return {
            "status": "unavailable",
            "category": "tool",
            "code": "MYPY_MISSING",
            "message": "Install the typecheck optional dependency; no typecheck evidence exists",
        }
    if not 0 < timeout <= 60:
        raise ValueError("timeout must be 0..60")
    if (
        not files
        or len(files) > 32
        or sum(len(s.encode()) for s in files.values()) > 1048576
    ):
        raise ValueError("Project exceeds bounds")
    with tempfile.TemporaryDirectory(prefix="sanitizer-types-") as tmp:
        root = Path(tmp)
        paths = []
        (root / "empty.ini").write_text("[mypy]\n", encoding="utf-8")
        for name, source in files.items():
            path = Path(name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or ":" in name
                or "\\" in name
                or not name.endswith(".py")
            ):
                raise ValueError("Use relative Python paths")
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(source, encoding="utf-8")
            paths.append(str(target))
        command = [sys.executable, "-I", "-m", "mypy"]
        try:
            with tempfile.TemporaryFile() as output:
                proc = subprocess.run(
                    [
                        *command,
                        "--config-file",
                        str(root / "empty.ini"),
                        "--no-incremental",
                        "--follow-imports=skip",
                        "--show-error-codes",
                        *paths,
                    ],
                    stdout=output,
                    stderr=output,
                    timeout=timeout,
                    cwd=root,
                )
                output.seek(0)
                data = output.read(2097153)
        except subprocess.TimeoutExpired:
            return {
                "status": "unavailable",
                "category": "tool",
                "code": "TYPECHECK_TIMEOUT",
            }
        if len(data) > 2097152:
            return {
                "status": "unavailable",
                "category": "tool",
                "code": "TYPECHECK_OUTPUT_LIMIT",
            }
        text = data.decode(errors="replace")
        if (
            proc.returncode not in (0, 1)
            or proc.returncode == 1
            and ": error:" not in text
        ):
            return {
                "status": "unavailable",
                "category": "tool",
                "code": "TYPECHECK_FAILED",
                "output": text,
            }
        return {
            "status": "passed" if proc.returncode == 0 else "failed",
            "category": "model_response" if proc.returncode else "none",
            "output": text,
        }
