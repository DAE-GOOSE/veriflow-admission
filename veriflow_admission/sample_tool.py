"""Local read-only MCP server for the example."""
from mcp.server.fastmcp import FastMCP

service = FastMCP("example", log_level="ERROR")


@service.tool()
def measure(text: str) -> dict[str, int]:
    return {"count": len(text)}


@service.tool()
def reverse(text: str) -> dict[str, str]:
    return {"text": text[::-1]}


if __name__ == "__main__":
    service.run(transport="stdio")
