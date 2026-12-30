import os

from fastmcp import FastMCP

from srs.adapters import tmdb
from srs.adapters.history import PostgresHistory
from srs.application.recommend import Recommendations
from srs.infrastructure.auth import authentication
from srs.infrastructure.observability import configure
from srs.infrastructure.postgres import Postgres
from srs.presentation.tools import INSTRUCTIONS, register_tools


def build_server() -> FastMCP:
    auth = authentication()
    configure()
    database = Postgres(os.getenv("DATABASE_URL", ""))
    database.initialize()
    service = Recommendations(PostgresHistory(database), tmdb)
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
