"""02: Remove a leading BOM and a single complete Markdown code wrapper."""

from ..schemas import Diagnostic


def execute(ctx):
    if ctx.code.startswith("\ufeff"):
        ctx.code = ctx.code[1:]
        ctx.transformations.append("remove_utf8_bom")
    lines = ctx.code.splitlines(keepends=True)
    if (
        len(lines) >= 2
        and lines[0].strip() in ("```python", "```py", "```")
        and lines[-1].strip() == "```"
    ):
        ctx.code = "".join(lines[1:-1])
        ctx.transformations.append("unwrap_markdown_fence")
    if not ctx.code.strip():
        ctx.reject(Diagnostic("input", "EMPTY", "Wrapper contains no Python source"))
    ctx.baseline = ctx.code
