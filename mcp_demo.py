"""Exercise a full MCP round trip, optionally with a Chat Completions model."""
import argparse
import asyncio
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from veriflow_admission import Journal, canonical, parse
from veriflow_admission.adapters import candidate
from veriflow_admission.contracts import LOG, initial, replay
from veriflow_admission.core import require, shape

POLICY = Path(__file__).with_name("mcp-policy.json")


async def ask_model(model, tools):
    import httpx
    endpoint = os.environ.get("VERIFLOW_CHAT_URL", "http://127.0.0.1:11434/v1/chat/completions")
    headers = {}
    if os.environ.get("VERIFLOW_CHAT_KEY"):
        require(endpoint.startswith("https://"), "HTTPS required with an API key")
        headers["Authorization"] = "Bearer " + os.environ["VERIFLOW_CHAT_KEY"]
    prompt = ("Select a tool to count characters in 'VeriFlow'. Return only a JSON object "
              'with keys "tool" and "args" (an object). Available tools: ' +
              canonical({t.name: t.description for t in tools}) +
              ' The measure tool takes a string field named "text".')
    async with httpx.AsyncClient(timeout=60, trust_env=False) as http:
        response = await http.post(endpoint, headers=headers, json={
            "model": model, "messages": [{"role": "user", "content": prompt}]})
        response.raise_for_status()
    proposal = parse(candidate("chat", response.json()))
    shape(proposal, ("tool", "args"))
    require(proposal["args"] == {"text": "VeriFlow"}, "model changed the input")
    return proposal["tool"], proposal["args"]


async def run(db, model=None):
    policy = parse(POLICY.read_text(encoding="utf-8"))
    params = StdioServerParameters(command=sys.executable, args=[
        "-m", "veriflow_admission.proxy", "serve", str(POLICY), str(db),
        "--", sys.executable, "-m", "veriflow_admission.sample_tool"])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = (await client.list_tools()).tools
        print("VISIBLE", [t.name for t in tools])
        for name, args in [("reverse", {"text": "abc"}), ("measure", {"text": ""})]:
            blocked = await client.call_tool(name, args)
            require(blocked.isError, "unexpected success")
            print("BLOCKED", name, blocked.content[0].text)
        tool, args = await ask_model(model, tools) if model else ("measure", {"text": "VeriFlow"})
        result = await client.call_tool(tool, args)
        require(not result.isError and result.structuredContent == {"count": 8}, "invalid result")
        print("ADMITTED", result.structuredContent)
        head = result.meta["veriflow"]["head"]
    records = Journal(db, LOG, initial(policy)).history()
    print("VERIFIED", replay(policy, records, head), head)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="Opt into an OpenAI-compatible chat request")
    parser.add_argument("--db", type=Path)
    options = parser.parse_args()
    with TemporaryDirectory() as tmp:
        asyncio.run(run(options.db or Path(tmp)/"demo.db", options.model))
