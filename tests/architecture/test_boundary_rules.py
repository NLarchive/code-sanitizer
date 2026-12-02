"""Guardian test: enforce the layer rules in src/registry.json by scanning imports."""

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = json.loads((ROOT / "src" / "registry.json").read_text(encoding="utf-8"))
PACKAGE = REGISTRY["package"]
PACKAGE_ROOT = ROOT / REGISTRY["package_root"]
RULES = REGISTRY["dependency_rules"]
UNITS = REGISTRY["units"]


def unit_paths(unit):
    return [unit["path"], *unit.get("extra_paths", [])]


def unit_of_file(rel):
    for unit in UNITS:
        for p in unit_paths(unit):
            if rel == p or rel.startswith(p.rstrip("/") + "/"):
                return unit
    return None


def source_files():
    return sorted(PACKAGE_ROOT.rglob("*.py"))


def targets(path, tree):
    """Yield (module_name, lineno) for every import, resolving relative imports."""
    rel_parts = (PACKAGE, *path.relative_to(PACKAGE_ROOT).with_suffix("").parts)
    package_parts = rel_parts[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = list(package_parts[: len(package_parts) - (node.level - 1)])
                if node.module:
                    yield ".".join([*base, *node.module.split(".")]), node.lineno
                else:
                    for alias in node.names:
                        yield ".".join([*base, alias.name]), node.lineno
            elif node.module:
                yield node.module, node.lineno


def resolve_internal(module):
    """Map an internal module name to the longest existing file or package path."""
    parts = module.split(".")
    while parts:
        base = PACKAGE_ROOT.joinpath(*parts[1:])
        for candidate in (base.with_suffix(".py"), base / "__init__.py"):
            if candidate.is_file():
                return candidate.relative_to(ROOT).as_posix()
        parts.pop()
    return None


def violations():
    found = []
    for path in source_files():
        rel = path.relative_to(ROOT).as_posix()
        unit = unit_of_file(rel)
        if unit is None:
            found.append(f"{rel}: not covered by any unit in src/registry.json")
            continue
        allowed = {unit["layer"], *RULES[unit["layer"]]}
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for module, lineno in targets(path, tree):
            top = module.split(".")[0]
            if top == PACKAGE:
                target_rel = resolve_internal(module)
                target = unit_of_file(target_rel) if target_rel else None
                if target is None:
                    found.append(f"{rel}:{lineno}: unresolved internal import {module}")
                elif target["layer"] not in allowed:
                    found.append(
                        f"{rel}:{lineno}: {unit['layer']} may not import "
                        f"{target['layer']} ({module})"
                    )
            elif (
                top not in sys.stdlib_module_names
                and unit["layer"] not in REGISTRY["third_party_allowed_in"]
            ):
                found.append(
                    f"{rel}:{lineno}: third-party import {module} in {unit['layer']}"
                )
    return found


def test_layer_rules_hold():
    assert violations() == []


def test_core_has_no_outward_dependencies():
    assert RULES["core"] == []


def test_every_registered_path_exists_and_has_unique_id():
    ids = [u["id"] for u in UNITS]
    assert len(ids) == len(set(ids))
    for unit in UNITS:
        assert unit["layer"] in RULES, unit["id"]
        for p in unit_paths(unit):
            assert (ROOT / p).exists(), f"{unit['id']}: missing {p}"
        for t in unit["tests"]:
            assert (ROOT / t).is_file(), f"{unit['id']}: missing test {t}"
