"""07: Format source using isolated, pinned Ruff configuration."""

from ..deterministic_engine.tools import ruff


def execute(ctx):
    if ctx.options.format_code:
        updated = ruff(ctx.code, ctx.options.tool_timeout, "format")
        if updated != ctx.code:
            ctx.transformations.append("ruff_format")
            ctx.code = updated
