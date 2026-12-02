"""Validate src/registry.json and tasks.dag.json. Exit code 0 only when both are sound.

Checks: unique unit ids, known layers, existing paths and test files, every module under
the package covered by exactly one unit, and a task DAG with known dependencies, no
cycles, a verify command on every task, and no `done` task without one.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check_registry():
    problems = []
    reg = json.loads((ROOT / "src" / "registry.json").read_text(encoding="utf-8"))
    rules = reg["dependency_rules"]
    seen = set()
    owners = {}
    for unit in reg["units"]:
        uid = unit["id"]
        if uid in seen:
            problems.append(f"duplicate unit id {uid}")
        seen.add(uid)
        if unit["layer"] not in rules:
            problems.append(f"{uid}: unknown layer {unit['layer']}")
        for dep in rules.get(unit["layer"], []):
            if dep not in rules:
                problems.append(f"{uid}: rule references unknown layer {dep}")
        for rel in [unit["path"], *unit.get("extra_paths", [])]:
            target = ROOT / rel
            if not target.exists():
                problems.append(f"{uid}: missing path {rel}")
                continue
            files = [target] if target.is_file() else sorted(target.rglob("*.py"))
            for f in files:
                key = f.relative_to(ROOT).as_posix()
                if key in owners:
                    problems.append(f"{key}: claimed by {owners[key]} and {uid}")
                owners[key] = uid
        for t in unit.get("tests", []):
            if not (ROOT / t).is_file():
                problems.append(f"{uid}: missing test file {t}")
    for f in sorted((ROOT / reg["package_root"]).rglob("*.py")):
        key = f.relative_to(ROOT).as_posix()
        if key not in owners:
            problems.append(f"{key}: not registered in any unit")
    try:
        import tomllib

        declared = set(
            tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
                "tool"
            ]["setuptools"]["packages"]
        )
        actual = {"code_sanitizer"} | {
            "code_sanitizer."
            + p.parent.relative_to(ROOT / reg["package_root"])
            .as_posix()
            .replace("/", ".")
            for p in (ROOT / reg["package_root"]).rglob("__init__.py")
            if p.parent != ROOT / reg["package_root"]
        }
        if declared != actual:
            problems.append(
                f"pyproject packages differ from src/: {sorted(declared ^ actual)}"
            )
    except ImportError:  # Python < 3.11: the release gate runs on 3.11+
        pass
    untested = [u["id"] for u in reg["units"] if not u.get("tests")]
    return problems, f"{len(reg['units'])} units, untested: {untested or 'none'}"


def check_dag():
    problems = []
    dag = json.loads((ROOT / "tasks.dag.json").read_text(encoding="utf-8"))
    tasks = {t["id"]: t for t in dag["tasks"]}
    if len(tasks) != len(dag["tasks"]):
        problems.append("tasks.dag.json: duplicate task id")
    unit_ids = {
        u["id"] for u in json.loads((ROOT / "src/registry.json").read_text())["units"]
    }
    for t in tasks.values():
        if not t.get("verify"):
            problems.append(f"{t['id']}: missing verify command")
        if t["unit"] not in unit_ids and not t["unit"].startswith("global."):
            problems.append(f"{t['id']}: unknown unit {t['unit']}")
        for dep in t["dependsOn"]:
            if dep not in tasks:
                problems.append(f"{t['id']}: unknown dependency {dep}")
            elif t["status"] == "done" and tasks[dep]["status"] != "done":
                problems.append(f"{t['id']}: done but depends on unfinished {dep}")
    state = {}

    def visit(tid):
        if state.get(tid) == 1:
            problems.append(f"cycle through {tid}")
            return
        if state.get(tid) == 2:
            return
        state[tid] = 1
        for dep in tasks[tid]["dependsOn"]:
            if dep in tasks:
                visit(dep)
        state[tid] = 2

    for tid in tasks:
        visit(tid)
    return problems, f"{len(tasks)} tasks"


def main():
    failed = False
    for name, fn in (("registry", check_registry), ("tasks.dag", check_dag)):
        problems, detail = fn()
        print(("FAIL " if problems else "PASS ") + f"{name}: {detail}")
        for p in problems:
            print("     - " + p)
        failed = failed or bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
