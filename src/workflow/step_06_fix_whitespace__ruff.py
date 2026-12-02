"""06: Apply only selected whitespace fixes, never broad or unsafe autofixes."""

from ..deterministic_engine.tools import ruff


def execute(ctx):
    if ctx.options.fix_whitespace:
        updated = ruff(ctx.code, ctx.options.tool_timeout, "fix")
        if updated != ctx.code:
            ctx.transformations.append("ruff_whitespace")
            ctx.code = updated
