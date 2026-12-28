"""Run against an in-process MCP client when FastMCP is installed."""
import asyncio
import fastmcp

from srs.server import mcp


def test_mcp_tools():
    async def exercise():
        async with fastmcp.Client(mcp) as client:
            names = {t.name for t in await client.list_tools()}
            assert names == {"srs_ping", "probe_recommendation_context", "list_streaming_providers", "discover_available_movies"}
            result = await client.call_tool("srs_ping", {})
            assert not result.is_error
            result = await client.call_tool("probe_recommendation_context", {"themes": ["identità"]})
            assert not result.is_error
    asyncio.run(exercise())
