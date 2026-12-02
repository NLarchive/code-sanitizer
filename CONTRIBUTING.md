# Contributing

```bash
git clone https://github.com/NLarchive/code-sanitizer.git
cd code-sanitizer
python -m pip install -e ".[dev]"
python tools/release_check.py
```

`tools/release_check.py` runs every gate CI runs: task-registry validity, registry/layer checks, publish-set and
hygiene checks (no secrets, machine paths or broken links), Ruff lint and format, mypy,
the offline test suite from a clean export, a wheel build and a clean-venv install smoke
test. Use `--only lint,tests` to run a subset and `--list` to see gate names.

Ground rules:

- The default test suite must pass with no model server running. Live inference tests are
  opt-in: `CODE_SANITIZER_LIVE_TEST=1 python -m pytest tests/test_live.py -s`.
- New deterministic checks follow [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#adding-a-deterministic-tool):
  fixed argument lists, structured diagnostics, AST-preservation after any transformation.
- Never make preflight import or execute submitted code.
- Breaking changes to the report schema bump `schema_version` and get a CHANGELOG entry.

Planned work is tracked in `node.tasks.json` (root) and its child graphs
(`src/node.tasks.json`, `docs/node.tasks.json`). The repository map, layer rules and the verified task graph are in [AGENT.md](AGENT.md),
`src/registry.json` and `tasks.dag.json`. Add new modules to a registry unit; the guardian
test (`tests/architecture`) fails on any import that crosses a layer the wrong way.
