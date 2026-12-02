# Validation evidence

## Current release gate (2026-11-26, v0.1.0)

`python tools/release_check.py` runs every gate below; CI runs it on Linux and Windows
with Python 3.11, 3.12 and 3.13. Results are regenerated on every run and are not committed; the dated snapshots below are.

| Gate | What it proves |
|---|---|
| graphs | Task registries (`node.tasks.json`) are valid and their cross-references resolve |
| architecture | `src/registry.json` covers every module, layer import rules hold, `tasks.dag.json` is a sound DAG |
| publish_set | Required files present; no `.env`, local state or private material in the repo |
| hygiene | No secrets, machine-specific paths, private names or mojibake in public files |
| links | Every relative Markdown link resolves |
| lint / types | Ruff check and format, mypy on the package |
| tests | Offline suite passes from a **clean copy** of the published files |
| build / install | Wheel builds with its package data and license; installs in a fresh venv; the README library example and CLI exit codes (0 accepted, 1 rejected) hold |

Offline suite: **149 passed, 1 skipped** (the opt-in live test). The suite needs no model
server, network or container runtime.

## Live inference evidence (dated)

These runs need a model server or API key and are not repeated in CI.

- **2026-09-29, local gateway.** 6/6 sequential repair workloads passed with
  `Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`: missing colon, unclosed parenthesis, indentation,
  undefined name, missing commas and unused import. Each repair matched a trusted reference
  AST (ignoring docstrings and locations) before its behavioral assertions ran. The six
  workloads reported 3,314 tokens; valid Markdown-wrapped input used zero inference calls.
  Evidence: `docs/evidence/live_workloads.json`, `docs/evidence/live_tests.xml`,
  `docs/evidence/validation_summary.json` (snapshot of that day, including the older 110-test suite).
- **2026-09-29, endpoints.** `tools/run_endpoint_validation.py` started a temporary
  authenticated server and a separate `python -I` agent, which discovered OpenAPI, generated
  code through the gateway, checked token-free validation and rejection paths, repaired over
  HTTP, then repeated discovery, sanitization and repair over MCP stdio. No model-generated
  code was executed. Evidence: `docs/evidence/isolated_endpoint_agent.json`.
- **2026-11-05, NVIDIA API.** Repair through the Mistral Large 4 model card succeeded; SSE
  streaming returned finish reason `stop` and the result passed preflight. 48 worker
  processes sharing the SQLite quota file produced exactly 40 admissions and 8 deferrals in
  one rolling minute.

## Issues reproduced and fixed

| Issue | Fix |
|---|---|
| Submitted `noqa` comments could suppress enforced lint diagnostics | Ruff checks use `--ignore-noqa` as well as isolated configuration |
| Model could replace broken code with comments/docstrings/pass and pass repair | Reject empty repair candidates while preserving the previous source |
| Model could delete/change existing interfaces, including across multiple attempts | Compare definitions, argument signatures, return annotations, async kind, decorators and class bases against original parseable input |
| Repair reported unchanged and hashed the model response as original input | Track caller's original digest and actual code change, keeping the initial report separate |
| Malformed worker/gateway responses caused uncontrolled exceptions | Validate worker metadata, discovery, completion status and message shape; emit bounded failures |
| Child diagnostics accumulated unboundedly in host memory | Spool to temporary files, bound decoded output to 2 MiB per stream, retain tool timeouts |
| Oversized rejected source was still re-encoded/echoed; formatting could expand beyond the limit | Omit oversized input and roll back oversized transformed output |
| Float/bool configuration values could enter integer limits | Validate option and retry types explicitly |
| Lone-surrogate strings in JSON responses | Rejected with regression coverage |
| Deeply nested JSON request bodies | Deterministic 64-level JSON nesting limit, rejected with HTTP 400 |

Endpoint tests cover auth, origin/host, strict contracts, body limits, invalid UTF-8,
lone surrogates, malformed/deep/oversized-number JSON, busy admission and gateway failures.

## Remaining production gates

This validates a preflight library, CLI and local REST/MCP adapters, **not a deployed public
service or a general execution sandbox**. Public deployment still requires OS
memory/disk/CPU quotas, sandboxed behavioral tests and sustained-load tests. A model repair
still needs behavioral review: interface preservation is only available when the original
source parses, and preserving an interface does not prove preserved behavior. Six live
fixtures do not establish a general success rate or percentage savings. The project runner's
tests share a process with the generated code (see [PROJECT_RUNNER.md](PROJECT_RUNNER.md)).

## Reproduce

```bash
python -m pip install -e ".[dev]"
python tools/release_check.py
python -m pytest -q

# Opt-in, sequential, needs a local OpenAI-compatible gateway:
CODE_SANITIZER_LIVE_TEST=1 python -m pytest tests/test_live.py -q -s
python tools/live_validation.py
python tools/run_endpoint_validation.py
```

Run live commands sequentially; do not use pytest-xdist for gateway tests.
