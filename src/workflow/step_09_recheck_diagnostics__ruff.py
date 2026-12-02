"""09: Recheck the final source and block unresolved selected lint errors."""

from ..deterministic_engine.tools import ruff


def execute(ctx):
    ctx.diagnostics = ruff(ctx.code, ctx.options.tool_timeout, "check")
    ctx.blocked = bool(ctx.diagnostics)
