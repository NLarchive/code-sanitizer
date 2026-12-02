"""08: Reject and roll back formatting if the AST structure changed."""

from ..deterministic_engine.tools import inspect
from ..schemas import Diagnostic


def execute(ctx):
    result = inspect(ctx.code, ctx.options.tool_timeout, "compile")
    if not result["ok"] or result["fingerprint"] != ctx.fingerprint:
        ctx.code = ctx.baseline
        ctx.reject(
            Diagnostic(
                "ast",
                "AST_CHANGED",
                "Transformation rolled back: AST structure changed",
            )
        )
