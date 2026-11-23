import asyncio
from importlib.metadata import version

from mcp import Client

from mobidziennik.server import mcp


def test_ping_over_in_memory_client() -> None:
    async def run() -> tuple[list[str], object]:
        async with Client(mcp) as client:
            tools = await client.list_tools()
            result = await client.call_tool("ping", {})
            return [tool.name for tool in tools.tools], result.structured_content

    names, content = asyncio.run(run())
    assert names == ["ping"]
    assert content == {"result": version("mobi-mcp")}
