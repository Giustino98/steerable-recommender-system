import logging
import os
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import httpx
from fastmcp import FastMCP

from srs.adapters.history import PostgresHistory
from srs.adapters.tmdb import TmdbCatalog
from srs.application.recommend import Recommendations
from srs.infrastructure.auth import Viewer, authentication
from srs.infrastructure.http import HttpClient
from srs.infrastructure.observability import tracing
from srs.infrastructure.postgres import postgres
from srs.presentation.tools import INSTRUCTIONS, register_tools


@contextmanager
def build_server() -> Generator[FastMCP, None, None]:
    auth = authentication()
    with (
        tracing(),
        postgres(os.getenv("DATABASE_URL", ""), local=auth is None) as database,
        httpx.Client(
            timeout=12,
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=8),
        ) as http,
        ThreadPoolExecutor(max_workers=6) as workers,
    ):
        catalog = TmdbCatalog(
            HttpClient(http, per_second=20), os.getenv("TMDB_READ_TOKEN", "")
        )

        def service() -> Recommendations:
            viewer = auth.viewer() if auth else Viewer(subject="local")
            history = PostgresHistory.for_viewer(
                database, viewer.subject, claim_legacy=viewer.claim_legacy
            )
            return Recommendations(history, catalog, workers)

        server = FastMCP(
            "Steerable Recommender System",
            auth=auth,
            mask_error_details=True,
            instructions=INSTRUCTIONS,
        )
        register_tools(server, service)
        yield server


if __name__ == "__main__":
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with build_server() as server:
        server.run(
            transport="http",
            host=os.environ.get("SRS_HOST", "127.0.0.1"),
            port=int(os.environ.get("PORT", "8787")),
            path="/mcp",
        )
