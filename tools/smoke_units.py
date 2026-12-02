"""Run every registered unit's tests (python -m pytest -q <its test files>).

Usage: python tools/smoke_units.py [unit-id ...]
Exit code 0 only when every selected unit's tests pass. Units with no tests are
reported, not silently passed.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv):
    units = json.loads((ROOT / "src" / "registry.json").read_text(encoding="utf-8"))[
        "units"
    ]
    wanted = set(argv)
    failed = []
    for unit in units:
        if wanted and unit["id"] not in wanted:
            continue
        if not unit["tests"]:
            print(f"SKIP {unit['id']}: no tests registered")
            continue
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            *unit["tests"],
        ]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        tail = (proc.stdout.strip().splitlines() or [""])[-1]
        print(f"{'PASS' if proc.returncode == 0 else 'FAIL'} {unit['id']}: {tail}")
        if proc.returncode:
            failed.append(unit["id"])
            print(proc.stdout[-1500:])
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
