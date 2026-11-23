"""MCP server: tool definitions and transports."""

import argparse
from importlib.metadata import version

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("mobi-mcp")


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def ping() -> str:
    """Return the server version. Placeholder until the section tools exist."""
    return version("mobi-mcp")


def main() -> None:
    parser = argparse.ArgumentParser(description="mobiDziennik MCP server (read-only).")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.transport == "stdio":
        mcp.run()
    else:
        mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
