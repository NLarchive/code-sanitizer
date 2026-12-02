"""Separate-process agent exercising real HTTP and MCP transports.

No model-generated program is executed. All model inference uses LocalClient's
fixed loopback gateway default. Called by run_endpoint_validation.py.
"""

import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
from code_sanitizer.inference.local import LocalClient  # noqa: E402
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402


def request(path, data=None, authorized=True):
    headers = {"Content-Type": "application/json"}
    if authorized:
        headers["Authorization"] = "Bearer " + os.environ["CODE_SANITIZER_API_TOKEN"]
    req = Request(
        os.environ["SANITIZER_TEST_URL"] + path,
        data=None if data is None else json.dumps(data).encode(),
        headers=headers,
    )
    with urlopen(req, timeout=240) as response:
        return json.load(response)


def decode_result(result):
    assert not result.isError, result
    return json.loads(next(c.text for c in result.content if c.type == "text"))


async def main():
    evidence = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "agent_process_id": os.getpid(),
        "inference_base_url": "http://127.0.0.1:8000/v1",
        "checks": [],
        "passed": False,
    }
    output = ROOT / "docs/evidence/isolated_endpoint_agent.json"
    try:
        assert request("/health")["status"] == "alive"
        schema = request("/openapi.json")
        paths = list(schema["paths"])
        client = LocalClient()
        prompt = (
            "You are a local coding agent testing a Python sanitizer. The discovered HTTP routes are "
            + json.dumps(paths)
            + ". Generate only Python source for def double(x): returning x * 2. "
            "No imports, Markdown, or explanations. The code will be submitted for deterministic validation."
        )
        source = client.generate(prompt)
        clean = request("/api/v1/sanitize", {"source_code": source})
        assert clean["accepted"] and clean["inference_calls"] == 0, clean
        evidence["checks"].append(
            "HTTP sanitize accepted gateway-generated source with zero additional inference"
        )
        assert "def double(x):" in clean["code"], clean["code"]
        bypass = request("/api/v1/repair", {"source_code": clean["code"]})
        assert bypass["report"]["accepted"] and bypass["report"]["inference_calls"] == 0
        evidence["checks"].append("HTTP repair fast path avoided inference")
        broken = clean["code"].replace("def double(x):", "def double(x)", 1)
        rejected = request("/api/v1/sanitize", {"source_code": broken})
        assert not rejected["accepted"] and rejected["inference_calls"] == 0
        fixed = request("/api/v1/repair", {"source_code": broken, "max_attempts": 1})
        assert (
            fixed["report"]["accepted"] and fixed["report"]["inference_calls"] == 1
        ), fixed
        evidence["checks"].append(
            "HTTP repair corrected syntax through the local gateway"
        )
        evidence["http_repair"] = fixed
        evidence["agent_generation"] = {"model": client.model, "usage": client.usage}
        # Independent stdio server process; same engine, no inherited Python globals.
        entry = 'import runpy;runpy.run_module("code_sanitizer.server.mcp_server",run_name="__main__")'
        params = StdioServerParameters(command=sys.executable, args=["-I", "-c", entry])
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                names = [t.name for t in listed.tools]
                assert set(names) == {"sanitize_python_code", "repair_python_code"}
                evidence["mcp_tools"] = names
                mcp_clean = decode_result(
                    await session.call_tool(
                        "sanitize_python_code", {"source_code": source}
                    )
                )
                assert mcp_clean["accepted"] and mcp_clean["inference_calls"] == 0
                mcp_fixed = decode_result(
                    await session.call_tool(
                        "repair_python_code", {"source_code": broken, "max_attempts": 1}
                    )
                )
                assert (
                    mcp_fixed["report"]["accepted"]
                    and mcp_fixed["report"]["inference_calls"] == 1
                )
                evidence["mcp_repair"] = mcp_fixed
                evidence["checks"].append(
                    "MCP stdio discovery, sanitize and gateway repair passed"
                )
        audit_prompt = (
            "You are an independent local API test reviewer. Review only this observed evidence. "
            "Return only a JSON object with verdict ('pass' or 'fail') and limitations (array of strings). "
            "Pass means these local transport tests passed, NOT production security or behavioral proof. "
            "Do not claim tests beyond the evidence. Observed assertions: "
            + json.dumps(
                {
                    "checks": evidence["checks"],
                    "http_repair_accepted": fixed["report"]["accepted"],
                    "http_inference_calls": fixed["report"]["inference_calls"],
                    "mcp_repair_accepted": mcp_fixed["report"]["accepted"],
                    "mcp_inference_calls": mcp_fixed["report"]["inference_calls"],
                    "generated_code_executed": False,
                }
            )
        )
        audit_text = client.generate(audit_prompt).strip()
        if audit_text.startswith("```json") and audit_text.endswith("```"):
            audit_text = audit_text[7:-3].strip()
        audit = json.loads(audit_text)
        assert audit.get("verdict") == "pass", audit
        evidence["hostguard_review"] = audit
        evidence["agent_generation_and_review"] = {
            "model": client.model,
            "usage": client.usage,
        }
        evidence["passed"] = True
    except BaseException as exc:
        evidence["error"] = str(exc)
        raise
    finally:
        output.parent.mkdir(exist_ok=True)
        output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        print(
            json.dumps({"passed": evidence["passed"], "checks": evidence["checks"]}),
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(main())
