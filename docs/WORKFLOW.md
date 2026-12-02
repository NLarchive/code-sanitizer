# The ten steps

Every row maps to one descriptive file under `src/workflow/`.

| Step | File | Tool and result |
|---|---|---|
| 01 | `step_01_bound_input__utf8.py` | Bound UTF-8 size, reject empty/invalid input, hash input |
| 02 | `step_02_unwrap_transport__deterministic.py` | Remove only a leading BOM and a complete outer Markdown fence |
| 03 | `step_03_parse_syntax__ast.py` | Isolated AST worker: syntax diagnostics and AST fingerprint |
| 04 | `step_04_check_context__compile.py` | Compile without executing: reject invalid return/break/await contexts |
| 05 | `step_05_collect_diagnostics__ruff.py` | Ruff checks E4/E7/E9/F, ignoring submitted noqa; collect unresolved diagnostics |
| 06 | `step_06_fix_whitespace__ruff.py` | Ruff fixes only W291/W292/W293; no unsafe fixes or import removal |
| 07 | `step_07_format_source__ruff.py` | Ruff formatting with isolated configuration |
| 08 | `step_08_verify_preservation__ast.py` | Compile again and compare AST fingerprints; roll back structural changes |
| 09 | `step_09_recheck_diagnostics__ruff.py` | Require zero remaining selected lint diagnostics |
| 10 | `step_10_finalize_report__sha256.py` | Output hash and serializable report, including skipped/failed stages |

The runner stops processing after a blocking failure but always finalizes a report.
Syntax errors never launch Ruff or inference automatically. Tool failure is a rejection,
not a pass. Source line coordinates refer to the current normalized source returned in
`code`, not necessarily the original Markdown-wrapped input.

Optional repair wraps this pipeline: preflight → return if accepted → bounded model
repair → rerun all ten steps. Input/size/tool failures never trigger inference.
Up to three repair attempts are allowed; default one. Failed repair stays rejected.
Reports count logical generation calls, not HTTP retry attempts. Token usage is taken
from the provider's response, not estimated from characters.

None of the ten steps imports or executes the submitted code. Running a project's tests
is a separate, optional step: see [PROJECT_RUNNER.md](PROJECT_RUNNER.md). For HTTP and MCP
see [ENDPOINTS.md](ENDPOINTS.md).

Oversized input is omitted from rejected reports. Repair reports hash the original caller
input, record actual changes, and mark inference attempts. See [VALIDATION.md](VALIDATION.md)
for hardening and the limits of model-based repair.
