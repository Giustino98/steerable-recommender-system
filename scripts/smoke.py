import asyncio
import json
import sys
import time

from fastmcp import Client

URL = "http://127.0.0.1:8787/mcp"
PROBE = "probe_recommendation_context"
WRITES = {
    "choose_movie",
    "expand_recommendation",
    "record_title_feedback",
    "start_recommendation",
    "finish_recommendation",
    "record_movie_feedback",
    "mark_movies_seen",
    "configure_streaming",
    "more_recommendations",
}
NAMES = WRITES | {
    "widget_action",
    "selection_state",
    "review_choice",
    "direction_picker",
    "streaming_picker",
    "movie_history",
    "srs_ping",
    PROBE,
    "list_streaming_providers",
    "discover_available_movies",
}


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
    assert {t.name for t in tools if not t.annotations.readOnlyHint} == WRITES
    print("MCP tools", len(tools))
    async with Client(URL, timeout=15) as client:
        ping = await call(client, "srs_ping", {})
        assert ping["stage"] == "M4" and ping["version"] == "0.7.0", ping
        for tool in tools:
            if tool.name in {"start_recommendation", "discover_available_movies"}:
                assert "filters" in tool.inputSchema["properties"]
                assert '"director"' in json.dumps(tool.inputSchema)
        invalid_filters = await call(
            client,
            "discover_available_movies",
            {
                "country": "IT",
                "provider_ids": [8],
                "filters": {"year_from": 2000, "year_to": 1999},
            },
        )
        assert invalid_filters["code"] == "invalid_input"
        print("srs_ping:", ping)
        expected = dict(
            themes=["orologi astronomici"],
            tone="contemplativo",
            discovery=35,
            max_runtime=97,
        )
        echo = await call(client, PROBE, expected)
        assert echo["received"] == expected, echo
        blank = await call(client, PROBE, {"themes": []})
        assert blank["received"] == dict(
            themes=[], tone=None, discovery=None, max_runtime=None
        )
        print("Probe: exact synthetic echo, then empty input stays empty")
        invalid = await call(client, PROBE, {"themes": [], "discovery": 101})
        assert invalid["code"] == "invalid_input"
        assert "searches" in await call(client, "movie_history", {})
        if not ping["catalog_configured"]:
            result = await client.call_tool(
                "list_streaming_providers", {"country": "IT"}, raise_on_error=False
            )
            assert result.is_error


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run without -O so checks are enabled.")
    asyncio.run(main())
