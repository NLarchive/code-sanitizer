"""Explicit step registry is the extension point for new deterministic tools."""

from time import perf_counter
from ..schemas import Diagnostic, Options, Report, StepRecord
from ..deterministic_engine.tools import ToolError
from .context import Context
from . import (
    step_01_bound_input__utf8,
    step_02_unwrap_transport__deterministic,
    step_03_parse_syntax__ast,
    step_04_check_context__compile,
    step_05_collect_diagnostics__ruff,
    step_06_fix_whitespace__ruff,
    step_07_format_source__ruff,
    step_08_verify_preservation__ast,
    step_09_recheck_diagnostics__ruff,
    step_10_finalize_report__sha256,
)

STEPS = (
    step_01_bound_input__utf8,
    step_02_unwrap_transport__deterministic,
    step_03_parse_syntax__ast,
    step_04_check_context__compile,
    step_05_collect_diagnostics__ruff,
    step_06_fix_whitespace__ruff,
    step_07_format_source__ruff,
    step_08_verify_preservation__ast,
    step_09_recheck_diagnostics__ruff,
    step_10_finalize_report__sha256,
)


def sanitize(code: str, options: Options | None = None) -> Report:
    started = perf_counter()
    ctx = Context(code, options or Options())
    for number, module in enumerate(STEPS, 1):
        step_start = perf_counter()
        status = "skipped"
        if not ctx.blocked or number == 10:
            try:
                module.execute(ctx)
                if (
                    number in (6, 7)
                    and len(ctx.code.encode("utf-8")) > ctx.options.max_bytes
                ):
                    ctx.code = ctx.baseline
                    ctx.reject(
                        Diagnostic(
                            "input",
                            "SIZE",
                            "Transformed source exceeds the byte limit; rolled back",
                        )
                    )
                status = "failed" if ctx.blocked and number != 10 else "passed"
            except ToolError as exc:
                ctx.reject(Diagnostic("tool", "UNAVAILABLE", str(exc)))
                status = "failed"
        ctx.steps.append(
            StepRecord(
                number,
                module.__name__.rsplit(".", 1)[-1],
                status,
                round((perf_counter() - step_start) * 1000, 3),
            )
        )
    return Report(
        not ctx.blocked,
        ctx.code,
        ctx.code != code,
        ctx.diagnostics,
        ctx.transformations,
        ctx.steps,
        round((perf_counter() - started) * 1000, 3),
        ctx.input_sha256,
        ctx.output_sha256,
    )
