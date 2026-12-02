"""04: Compile without execution to reject return/break/await outside context."""

from ..deterministic_engine.tools import inspect
from ..schemas import Diagnostic


def execute(ctx):
    result = inspect(ctx.code, ctx.options.tool_timeout, "compile")
    if not result["ok"]:
        ctx.reject(
            Diagnostic(
                "compile",
                result["code"],
                result["message"],
                result["line"],
                result["column"],
                result["context"],
            )
        )
