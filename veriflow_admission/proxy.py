"""stdio to stdio MCP proxy. Only the operator supplies the child command."""
import argparse
import asyncio
import sqlite3
import sys
from pathlib import Path

from . import Journal, canonical, parse
from .contracts import LOG, admit, initial, record, replay, schema
from .core import require


def unpack(response):
    require(not response.isError, "upstream error")
    if response.structuredContent is not None:
        return response.structuredContent
    require(len(response.content) == 1 and response.content[0].type == "text",
            "expected one JSON object")
    return parse(response.content[0].text)


async def serve(policy, journal, command, timeout):
    from mcp import ClientSession, StdioServerParameters, types
    from mcp.client.stdio import stdio_client
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server

    upstream = StdioServerParameters(command=command[0], args=command[1:])
    server = Server("veriflow-admission")

    async with stdio_client(upstream) as streams, ClientSession(*streams) as client:
        async with asyncio.timeout(timeout):
            await client.initialize()
            tools = (await client.list_tools()).tools
        for key in policy["tools"]:
            require(sum(t.name == key for t in tools) == 1, "missing or duplicate tool")

        @server.list_tools()
        async def visible():
            return [types.Tool(name=k, description=s["description"],
                               inputSchema=schema(s["input"]), outputSchema=schema(s["output"]),
                               annotations=types.ToolAnnotations(readOnlyHint=True))
                    for k, s in sorted(policy["tools"].items())]

        @server.call_tool(validate_input=False)
        async def call(name, arguments):
            stage = "input"
            try:
                admit(policy, name, arguments)
                stage = "upstream"
                async with asyncio.timeout(timeout):
                    response = await client.call_tool(name, arguments)
                stage = "output"
                data = unpack(response)
                receipt = record(journal, policy, name, arguments, data)
                return types.CallToolResult(
                    content=[types.TextContent(type="text", text=canonical(data))],
                    structuredContent=data,
                    _meta={"veriflow": {"head": receipt["head"], "version": receipt["version"]}})
            except Exception:
                # Never forward child errors, free text or stack traces.
                return types.CallToolResult(isError=True, content=[
                    types.TextContent(type="text", text=f"veriflow: {stage} rejected")])

        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())


def main():
    parser = argparse.ArgumentParser(prog="veriflow-mcp")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--timeout", type=int, default=15, choices=range(1, 301), metavar="SECONDS")
    verify = sub.add_parser("verify")
    for p in (s, sub.add_parser("export"), verify):
        p.add_argument("policy", type=Path)
        if p is verify:
            p.add_argument("history", type=Path)
            p.add_argument("head")
        else:
            p.add_argument("db", type=Path)
    s.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        policy = parse(args.policy.read_text(encoding="utf-8-sig"))
        if args.cmd == "verify":
            records = parse(args.history.read_text(encoding="utf-8-sig"))
            print("VERIFIED", replay(policy, records, args.head), args.head)
        elif args.cmd == "export":
            require(args.db.is_file(), "database not found")
            records = Journal(args.db, LOG, initial(policy)).history()
            sys.stdout.buffer.write(canonical(records).encode())
        else:
            command = args.command
            if command[:1] == ["--"]:
                command = command[1:]
            require(command, "missing child command")
            journal = Journal(args.db, LOG, initial(policy))
            asyncio.run(serve(policy, journal, command, args.timeout))
    except (OSError, sqlite3.Error, ValueError, ImportError, ExceptionGroup) as exc:
        print("FAILED", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
