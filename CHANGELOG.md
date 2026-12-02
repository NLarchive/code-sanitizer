# Changelog

## Unreleased

- Source moved to the standard `src/` layout; automation scripts moved from `scripts/` to
  `tools/`; dated validation snapshots moved from `reports/` to `docs/evidence/`.
- Added `AGENT.md`, `src/registry.json` (layers, units, tests) and a guardian test that
  enforces the layer import rules. Shared exceptions now live in `errors.py` and the
  `Generator` protocol in `ports.py` (old import locations still work), which removes an
  import cycle between `assessment` and `inference`.
- `pydantic` is capped below 2.14 in the `server`, `mcp` and `dev` extras: `mcp==1.9.0` fails to import on 2.14.
- Fixed path lookups that still used the old layout (`tools/run_endpoint_validation.py`, optional mypy fallback).
- Task registries (`node.tasks.json`) are published with machine paths and private tool names scrubbed; the hygiene gate now applies to them.
- Added tests for `project_runner`; filtered the third-party Starlette TestClient deprecation warning; removed the optional-mypy fallback that read a private `.local/` folder.
- Generated project maps are no longer published.

## 0.1.0 — 2026-11-26

First public release.

- Ten-step deterministic preflight (UTF-8 bounds, fence unwrap, AST, compile context,
  Ruff diagnostics, whitespace fixes, formatting, AST preservation, recheck, SHA-256 report).
- Bounded LLM repair (0–3 attempts) with interface preservation and re-validation;
  providers: local OpenAI-compatible gateway, NVIDIA API, or a custom registry.
- JSON CLI, authenticated loopback REST API with SSE repair, MCP stdio server.
- Optional Podman project runner, optional mypy and project-inventory adapters.
- Distribution renamed to `nlarchive-code-sanitizer` (import name unchanged:
  `code_sanitizer`). Live-test switch is now `CODE_SANITIZER_LIVE_TEST`
  (`APP_GEN_LIVE_TEST` still accepted).
- `DeferredClient.generate` accepts `max_tokens`, matching the repair protocol.
- The project-inventory adapter no longer has a machine-specific default tool path.
