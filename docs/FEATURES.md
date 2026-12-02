# Feature inventory

Python 3.11+ standalone package, import name `code_sanitizer`. Library `sanitize()`,
JSON CLI `sanitize`/`repair` (stdin or file, `--no-format`, bounded `--max-attempts`),
authenticated loopback REST and MCP stdio. All route payloads and limits are documented
in [ENDPOINTS.md](ENDPOINTS.md) and the live OpenAPI schema.

**Deterministic pipeline.** Bound UTF-8 input and hash; unwrap a single Markdown
transport fence; AST parse; compile context check without execution; collect Ruff
diagnostics; fix permitted whitespace; format; verify AST preservation; recheck
diagnostics; finalize hashes and report. Ten step timings and statuses, changes,
transformations, diagnostic locations and tool errors are retained. No submitted
module imports or source execution. Bounded subprocess tool timeouts and source
sizes, rollback on semantic AST changes, zero inference for `sanitize`.

**Repair.** Validates first and makes at most 0..3 model attempts only when needed;
revalidates generated source. Providers are resolved from a registry: a local
OpenAI-compatible gateway (loopback-only URL, proxy bypass, redirect refusal, sequential
admission, limited 429/503 retries, model discovery, optional SSE and thinking control)
or NVIDIA's API (model cards, rolling-minute rate limit, quota shared across workers via
SQLite, bounded 429 retry). Token usage, model ID and inference events are reported;
incomplete outputs are rejected.

**REST.** Bearer authorization, origin/host checks, strict schemas, body bounds and read
timeout, bounded admission, one concurrent repair. SSE repair reports started,
keep-alives, final report or error. MCP shares the service implementation.

**Reports** carry `accepted`, `code`, `changed`, `diagnostics`, `transformations`,
`steps`, SHA-256 hashes, `duration_ms`, `inference_calls`, `sandbox_required` and
`schema_version`. Options configure byte limit, tool timeout, formatting and whitespace
for library callers.

**Beyond single files.** Deterministic error assessment, static project interface checks,
an optional mypy adapter (missing tool reports `unavailable`, never pass), an optional
external project-inventory adapter, and the optional [Podman project runner](PROJECT_RUNNER.md).

See [WORKFLOW.md](WORKFLOW.md), [ARCHITECTURE.md](ARCHITECTURE.md) and
[VALIDATION.md](VALIDATION.md). Public network hosting requires separate implementation.
