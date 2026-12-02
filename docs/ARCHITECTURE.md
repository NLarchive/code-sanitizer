# Boundaries and extension guide

## Layers

The authoritative map is [`src/registry.json`](../src/registry.json); the rules are
enforced by `tests/architecture/test_boundary_rules.py` and described in
[AGENT.md](../AGENT.md).

| Layer | Contents | May import |
|---|---|---|
| core | `schemas.py`, `errors.py`, `ports.py`, `assessment.py` | standard library |
| infrastructure/tools | `deterministic_engine/` | core |
| infrastructure/adapters | `inference/` | core |
| workflows | `workflow/`, `repair.py`, `project_graph.py` | core, infrastructure/tools |
| gateway | `cli.py`, `server/`, `project_runner.py`, package facade | all layers; only place for FastAPI/MCP |

Workflows receive inference through the `Generator` port, so only the gateway ever
binds an adapter to a workflow.

## Modules

- `schemas.py`: portable report, diagnostic, options and step contracts.
- `deterministic_engine/`: AST subprocess worker, bounded Ruff adapters, optional mypy
  adapter and optional external project-inventory adapter.
- `workflow/`: explicit ten-stage registry, shared context, one file per step.
- `inference/`: provider registry, local OpenAI-compatible client, NVIDIA adapter with
  model cards, shared HTTP transport and rate limiter. Never imported by `sanitize`.
- `repair.py`: bounded repair orchestration; no inference for accepted input.
- `assessment.py`, `project_graph.py`: deterministic error classification and static
  project interface checks.
- `project_runner.py`: optional Podman runner for a small project's tests.
- `cli.py`: thin JSON command-line transport.
- `server/`: authenticated loopback REST and MCP stdio adapters over one shared service.
- `tests/`: preservation, rejection, failures, hardening, optional real inference.

## Meaning of acceptance

Acceptance means current-interpreter syntax, compile context, selected static lint checks,
and preservation across deterministic formatting passed. It does **not** prove behavior,
type correctness, dependency availability, absence of malicious code, or safe execution.
AST equivalence excludes location attributes; formatting can affect line-number inspection,
source introspection, tracebacks, coverage and tooling comments. Preserve the original source
and transformation report when those details matter. Quote balancing, guessed blocks,
missing `pass`, escape rewriting and indentation guessing are deliberately absent.

Submitted code is never executed. Parser workers use `python -I`, fixed tool arguments,
fixed virtual filename and a per-process timeout. Input is limited to 256 KiB by default
(maximum configurable 1 MiB). Ruff ignores project config (`--isolated`) and user-selected
rules. These are process/input bounds, not OS memory quotas or a security sandbox.
The local REST adapter bounds request bodies before JSON decoding, requires a bearer
token, and limits concurrency without an unbounded queue. Public hosting still needs OS
resource limits, deployment-level isolation and sustained-load validation.
Run tests of generated code only in an isolated environment such as
[the project runner](PROJECT_RUNNER.md); never expose host shell execution.

The local inference client accepts only loopback HTTP URLs, bypasses proxies, refuses
redirects, discovers the loaded model, serializes requests across instances in one process,
and waits four seconds on 429/503 (four attempts maximum). The gateway itself remains
responsible for cross-process admission and hardware protection. No hardware settings,
model swaps, background jobs, or silent cloud fallbacks are introduced.

## Adding a deterministic tool

1. Add a bounded adapter to `deterministic_engine/`; use fixed argument lists, never shell text.
2. Return structured diagnostics, or raise `ToolError` for infrastructure failures.
3. Add a descriptive workflow stage and register it explicitly in `STEPS`.
4. State whether it changes source; keep AST-preservation checks after transformations.
5. Test literals, comments, idempotence, failure paths, input limits and zero inference calls.
6. Update the workflow table and version the JSON schema for breaking contract changes.

Keep tests deterministic; live inference is opt-in and sequential. The default suite
must pass with no gateway running. Do not infer savings percentages from this small suite.

## Hardening

Enforced lint checks ignore submitted `noqa` directives. Parser protocol metadata and
completion responses are validated. Tool stdout/stderr are spooled to temporary files
and decoded only within 2 MiB bounds; this is not a filesystem quota, so deployment still
needs OS resource limits. Oversized original inputs are omitted from rejected reports.
Formatting that exceeds the configured source budget is rolled back.

Repair preserves caller provenance and returns a rejection on infrastructure failures.
Comments/docstrings/pass-only model answers cannot count as repairs. For originally
parseable source, definitions and interfaces are protected across all repair attempts.
This does not prove equivalent behavior; broken syntax cannot always yield an interface
contract. `LocalClient.usage` retains the latest 100 usage entries to bound client memory.
