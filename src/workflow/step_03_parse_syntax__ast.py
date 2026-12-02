"""03: Parse in an isolated worker and capture the normalized AST fingerprint."""

from ..deterministic_engine.tools import inspect
from ..schemas import Diagnostic


def execute(ctx):
    result = inspect(ctx.code, ctx.options.tool_timeout)
    if not result["ok"]:
        ctx.reject(
            Diagnostic(
                "ast",
                result["code"],
                result["message"],
                result["line"],
                result["column"],
                result["context"],
            )
        )
    else:
        ctx.fingerprint = result["fingerprint"]
