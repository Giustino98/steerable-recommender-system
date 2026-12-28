"""Run against the loopback M0 server with TMDB_READ_TOKEN unset."""
import asyncio
import json
import sys
import time

from fastmcp import Client

URL = "http://127.0.0.1:8787/mcp"
PROBE = "probe_recommendation_context"
NAMES = {"srs_ping", PROBE, "list_streaming_providers", "discover_available_movies"}


async def call(client, name, args):
    result = await client.call_tool(name, args)
    assert not result.is_error, name
    return result.structured_content or json.loads(result.content[0].text)


async def main():
    deadline = time.monotonic() + 30
    while True:
        try:
            async with Client(URL, timeout=10) as client:
                tools = await client.list_tools()
            break
        except Exception:
            if time.monotonic() >= deadline:
                raise
            await asyncio.sleep(0.5)

    assert {t.name for t in tools} == NAMES
    assert all(t.annotations.readOnlyHint for t in tools)
    print("MCP discovery: four read-only tools")
    async with Client(URL, timeout=15) as client:
        ping = await call(client, "srs_ping", {})
        assert ping == {"status": "ok", "version": "0.1.0", "stage": "M0"}, ping
        print("srs_ping:", ping)
        expected = dict(themes=["orologi astronomici"], tone="contemplativo",
                        discovery=35, max_runtime=97)
        echo = await call(client, PROBE, expected)
        assert echo["received"] == expected, echo
        blank = await call(client, PROBE, {"themes": []})
        assert blank["received"] == dict(themes=[], tone=None, discovery=None, max_runtime=None)
        print("Probe: exact synthetic echo, then empty input stays empty")
        for name, args, reason in [
            (PROBE, {"themes": [], "discovery": 101}, "Discovery"),
            ("list_streaming_providers", {"country": "IT"}, "TMDB_READ_TOKEN"),
            ("discover_available_movies", {"country": "IT", "provider_ids": [8]}, "TMDB_READ_TOKEN"),
        ]:
            result = await client.call_tool(name, args, raise_on_error=False)
            assert result.is_error and reason in result.content[0].text, name
            print(name, "rejected as expected:", reason)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run without -O so checks are enabled.")
    asyncio.run(main())
