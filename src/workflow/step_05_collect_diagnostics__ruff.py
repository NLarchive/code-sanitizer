"""05: Collect static diagnostics without invoking submitted imports."""

from ..deterministic_engine.tools import ruff


def execute(ctx):
    ctx.diagnostics = ruff(ctx.code, ctx.options.tool_timeout, "check")
