"""MCP transport layer for M0. No frontend or recommendation algorithm yet."""
import os
from fastmcp import FastMCP
from srs import catalog, core

mcp = FastMCP("Steerable Recommender System — M0")
READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True}


@mcp.tool(annotations={**READ_ONLY, "openWorldHint": False})
def srs_ping() -> dict:
    """Use to test connectivity to the SRS MCP server. No user data needed."""
    return {"status": "ok", "version": "0.1.0", "stage": "M0"}


@mcp.tool(annotations={**READ_ONLY, "openWorldHint": False})
def probe_recommendation_context(themes: list[str], tone: str | None = None,
                                 discovery: int | None = None, max_runtime: int | None = None) -> dict:
    """Echo a film intent for an explicit, user-authorized feasibility test. Use only short non-sensitive film preferences already known or supplied by the user. Never send raw chats, names, personal circumstances, sensitive data, or invent unknown preferences. Use [] or null for unknowns. Discovery is 0–100; max_runtime is minutes. This tool cannot read memory directly."""
    return core.context_probe(themes, tone, discovery, max_runtime)


@mcp.tool(annotations=READ_ONLY)
def list_streaming_providers(country: str = "IT") -> dict:
    """List live TMDB movie streaming provider IDs for a country (ISO two letters). Requires server-side TMDB token."""
    return catalog.providers(country)


@mcp.tool(annotations=READ_ONLY)
def discover_available_movies(country: str, provider_ids: list[int], genre_ids: list[int] | None = None,
                              max_runtime: int | None = None, limit: int = 5) -> dict:
    """Discover movies included in subscriptions for the given country and TMDB provider IDs. Call list_streaming_providers first if IDs are unknown. Do not send personal information. No personalized ranking yet. Live TMDB data can lag actual platform catalogs."""
    return catalog.discover(country, provider_ids, genre_ids, max_runtime, limit)


if __name__ == "__main__":
    mcp.run(transport="http", host=os.environ.get("SRS_HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8787")), path="/mcp")
