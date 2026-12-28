import os

from fastmcp import FastMCP

from srs.application.recommend import Recommendations
from srs.infrastructure import tmdb
from srs.infrastructure.auth import authentication
from srs.infrastructure.history import PostgresHistory
from srs.presentation.tools import INSTRUCTIONS, register_tools


def build_server() -> FastMCP:
    auth = authentication()
    service = Recommendations(PostgresHistory(), tmdb.discover)
    server = FastMCP(
        "Steerable Recommender System",
        auth=auth,
        mask_error_details=True,
        instructions=INSTRUCTIONS,
    )
    register_tools(server, service)
    return server


if __name__ == "__main__":
    build_server().run(
        transport="http",
        host=os.environ.get("SRS_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8787")),
        path="/mcp",
    )
