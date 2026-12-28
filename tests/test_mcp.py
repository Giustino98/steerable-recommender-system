import asyncio
import os

import fastmcp
import pytest

if os.getenv("SRS_TEST_DB") != "yes":
    pytest.skip("Run make test with an isolated database", allow_module_level=True)

from srs.infrastructure import tmdb
from srs.infrastructure.history import PostgresHistory
from srs.server import build_server


def test_mcp_tools(monkeypatch):
    db = PostgresHistory()
    with db.connect() as conn:
        conn.execute("TRUNCATE searches, feedback")

    def catalog(*args, **kwargs):
        assert kwargs["filters"].director == "Paul Thomas Anderson"
        return dict(
            country="IT",
            attribution="fixture",
            movies=[dict(tmdb_id=7, title="Example")],
        )

    monkeypatch.setattr(tmdb, "discover", catalog)
    mcp = build_server()

    async def exercise():
        async with fastmcp.Client(mcp) as client:

            async def call(name, **args):
                result = await client.call_tool(name, args)
                return result.structured_content

            query = dict(
                country="IT",
                provider_ids=[8],
                filters={"director": "Paul Thomas Anderson"},
                prefer=["retro"],
                avoid=[],
                remembered=["ephemeral"],
            )
            run = await call("start_recommendation", **query)
            finish = dict(run_id=run["run_id"], assessments=[])
            assert (await call("finish_recommendation", **finish))[
                "code"
            ] == "invalid_candidates"
            finish["assessments"] = [
                dict(
                    tmdb_id=7,
                    fit=95,
                    novelty=50,
                    violates_avoid=False,
                    evidence="ephemeral",
                )
            ]
            assert (await call("finish_recommendation", **finish))[
                "status"
            ] == "complete"
            assert (await call("finish_recommendation", **finish))[
                "code"
            ] == "unknown_run"
            assert (await call("record_movie_feedback", tmdb_id=90, reaction="seen"))[
                "code"
            ] == "unknown_movie"
            for reaction in ["seen", "liked"]:
                assert (
                    await call("record_movie_feedback", tmdb_id=7, reaction=reaction)
                )["status"] == "saved"
            history = await call("movie_history")
            assert history["searches"][0]["request"]["filters"] == query["filters"]
            assert "ephemeral" not in str(history)
            assert history["searches"][0]["movies"][0]["reaction"] == "liked"
            assert (await call("start_recommendation", **query))[
                "code"
            ] == "no_candidates"

    asyncio.run(exercise())
