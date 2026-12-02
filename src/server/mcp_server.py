"""MCP stdio tools. The launching agent owns the process; no HTTP listener."""

from mcp.server.fastmcp import FastMCP
from pydantic import StrictInt, StrictStr
from starlette.concurrency import run_in_threadpool
from .service import Service

mcp = FastMCP(
    "Code-Sanitizer",
    instructions="Validate Python without execution. Repair uses the configured inference provider. Acceptance still requires sandbox testing.",
)
service = Service()


@mcp.tool()
async def sanitize_python_code(source_code: StrictStr) -> dict:
    """Deterministic preflight; returns a Report dictionary and uses zero inference."""
    return await run_in_threadpool(service.sanitize, source_code)


@mcp.tool()
async def repair_python_code(
    source_code: StrictStr, max_attempts: StrictInt = 1
) -> dict:
    """Preflight then bounded repair; returns report, model and token usage."""
    return await run_in_threadpool(service.repair, source_code, max_attempts)


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
