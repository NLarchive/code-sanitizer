"""Release gate: every check that must pass before code-sanitizer is published.

Usage:
    python tools/release_check.py               # all gates
    python tools/release_check.py --only lint,tests
    python tools/release_check.py --list
    python tools/release_check.py --strict      # also fail on a stale git index

Gates run against the *publish set*: files git would commit (tracked or untracked,
minus .gitignore). Tests and the wheel build use a clean copy of that set, so
anything that only exists locally (benchmarks/, .local/, .internal/) cannot make
them pass by accident. Exit code 0 only when every selected gate passes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = "src"
REQUIRED_FILES = [
    "README.md",
    "LICENSE",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "pyproject.toml",
    ".gitignore",
    ".gitattributes",
    ".github/workflows/ci.yml",
    "node.tasks.json",
    "AGENT.md",
    "tasks.dag.json",
    "src/registry.json",
    "tools/validate_registry.py",
    "tests/architecture/test_boundary_rules.py",
]
FORBIDDEN = [
    re.compile(p)
    for p in (
        r"(^|/)\.env$",
        r"(^|/)\.env\.(?!example$)",
        r"\.sqlite3$",
        r"^\.internal/",
        r"^\.local/",
        r"^benchmarks/",
        r"(^|/)__pycache__/",
        r"\.egg-info/",
        r"^(build|dist)/",
        r"(^|/)PROJECT_SPEC\.md$",
    )
]
SECRET = re.compile(
    r"nvapi-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}"
    r"|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
MACHINE_PATH = re.compile(
    r"\b[A-Za-z]:[\\/]+(?:agent|tools|AI|web|Users|EDUCA|laragon)\b"
    r"|/Users/[A-Za-z]|/home/[a-z]",
    re.IGNORECASE,
)
PRIVATE_NAME = re.compile(r"(?i:\bapp_?gen\b)|HostGuard|\bCodex\b|Task Board")
MOJIBAKE = re.compile("\u00e2\u20ac|\u00e2\u2020|\u00c3[\u0080-\u00bf]")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".json",
    ".toml",
    ".txt",
    ".yml",
    ".yaml",
    ".cfg",
    ".ini",
    ".xml",
    ".example",
    "",
}
GRAPH = "node.tasks.json"


def run(cmd, cwd=ROOT, env=None, timeout=600):
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def publish_set():
    code, out = run(["git", "ls-files", "-co", "--exclude-standard", "-z"])
    if code != 0:
        raise SystemExit("git is required to compute the publish set: " + out)
    names = sorted({n for n in out.split("\0") if n})
    return [n for n in names if (ROOT / n).is_file()]


def text_files(files):
    for name in files:
        if Path(name).suffix in TEXT_SUFFIXES:
            try:
                yield name, (ROOT / name).read_text(encoding="utf-8")
            except UnicodeDecodeError:
                yield name, None


# ---------------------------------------------------------------- gates
def gate_graphs(files, ctx):
    problems = []
    graphs = [f for f in files if f.endswith(GRAPH)]
    ids_by_graph = {}
    for g in graphs:
        try:
            data = json.loads((ROOT / g).read_text(encoding="utf-8"))
        except ValueError as exc:
            problems.append(f"{g}: invalid JSON ({exc})")
            continue
        enums = data.get("enums", {})
        tasks = data.get("tasks", [])
        ids = [t.get("task_id") for t in tasks]
        if len(ids) != len(set(map(str, ids))):
            problems.append(f"{g}: duplicate task_id")
        ids_by_graph[g] = {str(i) for i in ids}
        for t in tasks:
            tid = t.get("task_id")
            for field in ("task_id", "task_name", "status", "priority"):
                if t.get(field) in (None, ""):
                    problems.append(f"{g}:{tid}: missing {field}")
            if t.get("status") not in enums.get("status", [t.get("status")]):
                problems.append(f"{g}:{tid}: status {t.get('status')!r} not in enums")
            if t.get("priority") not in enums.get("priority", [t.get("priority")]):
                problems.append(
                    f"{g}:{tid}: priority {t.get('priority')!r} not in enums"
                )
            if t.get("status") == "Done" and t.get("progress_percentage") != 100:
                problems.append(f"{g}:{tid}: Done but progress != 100")
            if t.get("status") == "Blocked" and not t.get("blocker_reason"):
                problems.append(f"{g}:{tid}: Blocked without blocker_reason")
        for t in tasks:
            for dep in t.get("dependencies") or []:
                pid = dep.get("predecessor_task_id", dep.get("task_id"))
                if str(pid) not in ids_by_graph[g]:
                    problems.append(
                        f"{g}:{t.get('task_id')}: unknown predecessor {pid}"
                    )
    for g in graphs:
        data = json.loads((ROOT / g).read_text(encoding="utf-8"))
        for t in data.get("tasks", []):
            child = t.get("child_graph")
            if child:
                cpath = (Path(g).parent / child["path"]).as_posix()
                if cpath not in ids_by_graph:
                    problems.append(f"{g}:{t['task_id']}: child graph {cpath} missing")
                else:
                    missing = {str(i) for i in child.get("taskIds", [])} - ids_by_graph[
                        cpath
                    ]
                    if missing:
                        problems.append(
                            f"{g}:{t['task_id']}: child ids {sorted(missing)} missing"
                        )
            parent = t.get("external_parent")
            if parent and not re.match(r"^[A-Za-z]:|^/", parent["path"]):
                ppath = os.path.normpath(Path(g).parent / parent["path"]).replace(
                    "\\", "/"
                )
                if (
                    ppath in ids_by_graph
                    and str(parent["taskId"]) not in ids_by_graph[ppath]
                ):
                    problems.append(
                        f"{g}:{t['task_id']}: parent task {parent['taskId']} missing"
                    )
    detail = f"{len(graphs)} graphs, {sum(len(v) for v in ids_by_graph.values())} tasks"
    return problems, detail


def gate_architecture(files, ctx):
    """Registry covers every module, layer rules hold, task DAG is sound."""
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import validate_registry
    finally:
        sys.path.pop(0)
    problems = []
    details = []
    for check in (validate_registry.check_registry, validate_registry.check_dag):
        found, detail = check()
        problems += found
        details.append(detail)
    return problems, "; ".join(details)


def gate_publish_set(files, ctx):
    problems = [f"required file missing: {r}" for r in REQUIRED_FILES if r not in files]
    for name in files:
        if any(p.search(name) for p in FORBIDDEN):
            problems.append(f"private/generated file in publish set: {name}")
    _, ignored = run(["git", "ls-files", "-ci", "--exclude-standard"])
    _, deleted = run(["git", "ls-files", "-d"])
    drift = [n for n in (ignored + "\n" + deleted).splitlines() if n.strip()]
    warning = ""
    if drift:
        warning = f"; git index is stale for {len(drift)} file(s) (run: git add -A)"
        if ctx["strict"]:
            problems.append("stale git index: " + ", ".join(drift[:8]))
    return problems, f"{len(files)} files{warning}"


def gate_hygiene(files, ctx):
    problems = []
    checked = 0
    for name, text in text_files(files):
        if text is None:
            problems.append(f"{name}: not valid UTF-8")
            continue
        checked += 1
        is_evidence = name.startswith("docs/evidence/")
        is_gate = name == "tools/release_check.py"
        for lineno, line in enumerate(text.splitlines(), 1):
            if SECRET.search(line):
                problems.append(f"{name}:{lineno}: possible secret")
            if MOJIBAKE.search(line) and not is_gate:
                problems.append(f"{name}:{lineno}: mojibake")
            if not is_gate and MACHINE_PATH.search(line):
                problems.append(f"{name}:{lineno}: machine-specific path")
            if not (is_evidence or is_gate) and PRIVATE_NAME.search(line):
                problems.append(
                    f"{name}:{lineno}: private name {PRIVATE_NAME.search(line).group(0)!r}"
                )
    return problems, f"{checked} text files"


def gate_links(files, ctx):
    problems = []
    fileset = set(files)
    count = 0
    for name, text in text_files([f for f in files if f.endswith(".md")]):
        for target in LINK.findall(text or ""):
            if re.match(r"^(https?:|mailto:|#)", target):
                continue
            count += 1
            path = target.split("#", 1)[0]
            resolved = os.path.normpath(Path(name).parent / path).replace("\\", "/")
            if resolved not in fileset and not any(
                f.startswith(resolved + "/") for f in fileset
            ):
                problems.append(f"{name}: broken link {target}")
    return problems, f"{count} relative links"


def gate_lint(files, ctx):
    problems = []
    for cmd in (
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--no-cache",
            SOURCE_DIR,
            "tests",
            "tools",
        ],
        [
            sys.executable,
            "-m",
            "ruff",
            "format",
            "--check",
            "--no-cache",
            SOURCE_DIR,
            "tests",
            "tools",
        ],
    ):
        code, out = run(cmd)
        if code:
            problems.append(" ".join(cmd[2:4]) + ": " + out[-800:])
    return problems, "ruff check + format"


def gate_types(files, ctx):
    cache = Path(ctx["tmp"]) / "mypy-cache"
    code, out = run(
        [
            sys.executable,
            "-m",
            "mypy",
            SOURCE_DIR,
            "--ignore-missing-imports",
            "--cache-dir",
            str(cache),
        ]
    )
    return ([out[-1200:]] if code else []), out.splitlines()[-1] if out else "mypy"


def export(files, ctx):
    if "export" not in ctx:
        dest = Path(ctx["tmp"]) / "export"
        for name in files:
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, target)
        ctx["export"] = dest
    return ctx["export"]


def gate_tests(files, ctx):
    dest = export(files, ctx)
    source = dest / "_import" / "code_sanitizer"
    shutil.copytree(
        dest / SOURCE_DIR,
        source,
        ignore=shutil.ignore_patterns("registry.json", "node.tasks.json"),
    )
    env = dict(os.environ, PYTHONPATH=str(source.parent), PYTHONDONTWRITEBYTECODE="1")
    env.pop("CODE_SANITIZER_LIVE_TEST", None)
    env.pop("APP_GEN_LIVE_TEST", None)
    junit = Path(ctx["tmp"]) / "junit.xml"
    code, out = run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--junitxml={junit}",
        ],
        cwd=dest,
        env=env,
        timeout=900,
    )
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import code_sanitizer,sys;print(code_sanitizer.__file__)",
        ],
        cwd=dest,
        env=env,
        capture_output=True,
        text=True,
    ).stdout.strip()
    problems = []
    if code:
        problems.append(out[-1500:])
    if not Path(probe).resolve().is_relative_to(source.resolve()):
        problems.append(
            f"tests imported code_sanitizer from {probe}, not the clean export"
        )
    summary = out.splitlines()[-1] if out else ""
    ctx["test_summary"] = summary
    return problems, f"clean export: {summary}"


def gate_build(files, ctx):
    dest = export(files, ctx)
    out_dir = Path(ctx["tmp"]) / "dist"
    code, out = run(
        [sys.executable, "-m", "build", "--outdir", str(out_dir), str(dest)], cwd=dest
    )
    if code:
        hint = (
            " (install the 'dev' extra for the build module)"
            if "No module named build" in out
            else ""
        )
        return [out[-1200:] + hint], "python -m build"
    wheels = list(out_dir.glob("*.whl"))
    if len(wheels) != 1:
        return ["expected exactly one wheel"], "python -m build"
    import zipfile

    names = zipfile.ZipFile(wheels[0]).namelist()
    problems = [
        f"wheel is missing {need}"
        for need in (
            "code_sanitizer/inference/providers.json",
            "code_sanitizer/inference/nvidia/provider.json",
        )
        if need not in names
    ]
    problems += [
        f"wheel contains {n}"
        for n in names
        if n.endswith((GRAPH, "registry.json", "tasks.dag.json"))
    ]
    if not any(n.endswith("licenses/LICENSE") for n in names):
        problems.append("wheel has no LICENSE")
    ctx["wheel"] = wheels[0]
    return problems, wheels[0].name


SMOKE = r"""
import json, subprocess, sys
from code_sanitizer import sanitize
r = sanitize("```python\nvalue=1\n```")
assert r.accepted and r.code == "value = 1\n" and r.inference_calls == 0, r.to_dict()
cli = [sys.argv[1], "sanitize", "-"]
ok = subprocess.run(cli, input="def double(x):\n    return x * 2\n", capture_output=True, text=True)
assert ok.returncode == 0 and json.loads(ok.stdout)["accepted"] is True, ok
bad = subprocess.run(cli, input="def f(:\n", capture_output=True, text=True)
assert bad.returncode == 1 and json.loads(bad.stdout)["accepted"] is False, bad
lint = subprocess.run(cli, input="import os\nx = 1\n", capture_output=True, text=True)
assert lint.returncode == 1 and "F401" in lint.stdout, lint
print("smoke ok")
"""


def gate_install(files, ctx):
    if "wheel" not in ctx:
        problems, _ = gate_build(files, ctx)
        if problems:
            return problems, "needs a wheel"
    env_dir = Path(ctx["tmp"]) / "venv"
    venv.EnvBuilder(with_pip=True, clear=True).create(env_dir)
    bindir = env_dir / ("Scripts" if os.name == "nt" else "bin")
    py = bindir / ("python.exe" if os.name == "nt" else "python")
    code, out = run(
        [str(py), "-m", "pip", "install", "-q", str(ctx["wheel"])], cwd=ctx["tmp"]
    )
    if code:
        return [out[-1200:]], "pip install wheel"
    cli = bindir / ("code-sanitizer.exe" if os.name == "nt" else "code-sanitizer")
    code, out = run([str(py), "-I", "-c", SMOKE, str(cli)], cwd=ctx["tmp"])
    return ([out[-1200:]] if code else []), "clean venv: library + CLI exit codes 0/1"


GATES = {
    "graphs": gate_graphs,
    "architecture": gate_architecture,
    "publish_set": gate_publish_set,
    "hygiene": gate_hygiene,
    "links": gate_links,
    "lint": gate_lint,
    "types": gate_types,
    "tests": gate_tests,
    "build": gate_build,
    "install": gate_install,
}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--only", help="comma-separated gate names")
    parser.add_argument("--list", action="store_true")
    parser.add_argument(
        "--strict", action="store_true", help="fail on a stale git index"
    )
    parser.add_argument(
        "--json", type=Path, help="also write results to this JSON file"
    )
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(GATES))
        return 0
    selected = args.only.split(",") if args.only else list(GATES)
    unknown = [g for g in selected if g not in GATES]
    if unknown:
        parser.error("unknown gate(s): " + ", ".join(unknown))
    files = publish_set()
    results = []
    with tempfile.TemporaryDirectory(prefix="code-sanitizer-release-") as tmp:
        ctx = {"tmp": tmp, "strict": args.strict}
        for name in selected:
            try:
                problems, detail = GATES[name](files, ctx)
            except Exception as exc:  # a crashing gate is a failing gate
                problems, detail = [f"{type(exc).__name__}: {exc}"], "error"
            status = "FAIL" if problems else "PASS"
            print(f"{status} {name:<12} {detail}")
            for p in problems[:25]:
                print("     - " + p.replace("\n", "\n       "))
            if len(problems) > 25:
                print(f"     ... {len(problems) - 25} more")
            results.append(
                {"gate": name, "status": status, "detail": detail, "problems": problems}
            )
    failed = [r["gate"] for r in results if r["status"] == "FAIL"]
    print("ALL GATES PASSED" if not failed else "FAILED: " + ", ".join(failed))
    if args.json:
        args.json.write_text(
            json.dumps({"python": sys.version.split()[0], "results": results}, indent=2)
            + "\n",
            encoding="utf-8",
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
