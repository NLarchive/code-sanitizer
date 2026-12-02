# AGENT.md — Repository map and rules for coding agents

> **Core law:** never guess file paths, invent interfaces, search unstructured directories,
> or claim success without a command that exits with code 0.

This repository follows the Atomic Unit topology (indexed registry, layered dependency
rules, guardian test, DAG of verified tasks), adapted to a published Python library:
units are the package's existing modules and sub-packages. `src/` *is* the package:
`pyproject.toml` maps it to the import name `code_sanitizer` (`package-dir`), so
`from code_sanitizer.workflow.runner import sanitize` still works after `pip install -e .`
(tools and tests need that install; there is no `src/code_sanitizer/` folder).
Metadata lives in one registry instead of per-directory manifests.

## Layout

```text
src/
  registry.json              # SOURCE OF TRUTH: layers, dependency rules, units, tests
  schemas.py errors.py ports.py assessment.py        # core
  deterministic_engine/                              # infrastructure/tools (AST, Ruff, mypy)
  inference/                                         # infrastructure/adapters (opt-in LLM)
  workflow/ repair.py project_graph.py               # workflows
  cli.py server/ project_runner.py __init__.py       # gateway (composition roots)
node.tasks.json              # project task registry (root); child graphs in src/ and docs/
tests/                       # unit tests; tests/architecture is the guardian test
tools/                       # release_check, validate_registry, smoke_units, live validation
docs/                        # public docs; docs/evidence = dated validation snapshots
tasks.dag.json               # verified task graph
.agent/workflows/            # playbooks: add a unit, verify architecture
```

## Dependency rules (enforced by `tests/architecture/test_boundary_rules.py`)

| Layer | May import |
|---|---|
| `core` | standard library only |
| `infrastructure/tools` | core |
| `infrastructure/adapters` | core |
| `workflows` | core, infrastructure/tools |
| `gateway` | everything above; the only place third-party packages (FastAPI, MCP) are allowed |

Consequences: workflows never import an inference adapter (they receive a `Generator`
from `core.ports`); adapters never import workflows; `core` raises and classifies errors
through `core.errors` without knowing any transport. Only the gateway wires an adapter
into a workflow.

## Execution loop

1. **Discover:** read `src/registry.json`; find the unit and its `tests`.
2. **Red:** run `python -m pytest -q <unit tests>`; confirm the expected failure.
3. **Implement** inside the unit, obeying the layer table. New module? Add it to a unit.
4. **Green:** re-run the unit tests until exit code 0.
5. **Gate:** `python tools/validate_registry.py`, `python -m pytest -q tests/architecture`,
   `python tools/smoke_units.py`, then `python tools/release_check.py`.
6. Mark a task `done` in `tasks.dag.json` only when its `verify` command exits 0.

## Hard rules

- Submitted source is never executed or imported by preflight.
- Inference is explicit and opt-in; `sanitize()` makes zero inference calls.
- Never commit `.env`, keys, `.local/`, `.internal/`, `benchmarks/` or generated specs.
