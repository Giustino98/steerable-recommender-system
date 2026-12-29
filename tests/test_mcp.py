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
        conn.execute(
            "TRUNCATE searches, feedback, user_settings, recommendation_sessions"
        )

    def sample(country, providers, genres, runtime, filters, excluded):
        assert filters.director == "Paul Thomas Anderson"
        return [dict(id=7, title="Example", genre_ids=[12])]

    monkeypatch.setattr(tmdb, "sample", sample)
    monkeypatch.setattr(
        tmdb,
        "verify",
        lambda *args: dict(
            tmdb_id=7,
            title="Example",
            genre_ids=[12],
            runtime=120,
            included_on=[{"name": "Fixture"}],
        ),
    )
    monkeypatch.setattr(
        tmdb,
        "providers",
        lambda country: dict(country=country, providers=[dict(id=8, name="Fixture")]),
    )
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
            await call(
                "configure_streaming", country="IT", provider_ids=[8], confirmed=True
            )
            assert (await call("movie_history"))["settings"]["provider_ids"] == [8]
            run = await call("start_recommendation", **query)
            with db.connect() as conn:
                assert "ephemeral" not in str(
                    conn.execute(
                        "SELECT payload FROM recommendation_sessions"
                    ).fetchone()
                )
            restored = PostgresHistory().load(run["run_id"])
            assert restored.pool[0]["tmdb_id"] == 7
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
            aspects = {"appreciated": ["liminal spaces"], "disliked": []}
            await call(
                "record_movie_feedback", tmdb_id=7, reaction="liked", aspects=aspects
            )
            history = await call("movie_history")
            assert history["taste_profile"][0]["appreciated"] == ["liminal spaces"]
            assert db.profile()[1] == {12: 1}
            assert (await call("more_recommendations", run_id=run["run_id"]))[
                "code"
            ] == "pool_exhausted"
            assert history["searches"][0]["request"]["filters"] == query["filters"]
            assert "ephemeral" not in str(history)
            assert history["searches"][0]["movies"][0]["reaction"] == "liked"
            assert (await call("start_recommendation", **query))[
                "code"
            ] == "no_candidates"

    asyncio.run(exercise())


def test_expired_run_and_concurrent_finish():
    from secrets import token_urlsafe

    from srs.domain.recommendations import Problem
    from srs.domain.retrieval import Plan, Session

    db = PostgresHistory()
    run = Session(
        session_id=token_urlsafe(10),
        run_id=token_urlsafe(10),
        state="assessing",
        request={},
        plan=Plan(),
        pool=[],
        shown=[],
        attribution="",
    )
    db.save(run, None)
    completed = run.model_copy(update={"state": "presented"})
    db.save(completed, run, [])
    with pytest.raises(Problem):
        db.save(completed, run, [])
    with db.connect() as conn:
        conn.execute(
            "UPDATE recommendation_sessions SET expires_at=now() WHERE run_id=%s",
            (run.run_id,),
        )
    with pytest.raises(Problem, match="expired"):
        db.load(run.run_id)
