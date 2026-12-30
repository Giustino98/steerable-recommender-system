import asyncio
import os

import fastmcp
import pytest

if os.getenv("SRS_TEST_DB") != "yes":
    pytest.skip("Run make test with an isolated database", allow_module_level=True)

from srs.adapters.history import PostgresHistory
from srs.adapters.tmdb import TmdbCatalog
from srs.infrastructure.postgres import postgres
from srs.server import build_server


@pytest.fixture
def database():
    with postgres(os.environ["DATABASE_URL"], local=True) as db:
        yield db


@pytest.fixture
def mcp():
    with build_server() as server:
        yield server


def test_mcp_tools(monkeypatch, database, mcp):
    db = PostgresHistory.for_viewer(database, "local")
    with database.connect() as conn:
        conn.execute(
            "TRUNCATE pending_choice, searches, feedback, user_settings, recommendation_sessions"
        )

    def sample(country, providers, genres, runtime, filters, excluded):
        assert filters.director == "Paul Thomas Anderson"
        return [dict(id=7, title="Example", genre_ids=[12])]

    monkeypatch.setattr(TmdbCatalog, "sample", staticmethod(sample))
    monkeypatch.setattr(
        TmdbCatalog,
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
        TmdbCatalog,
        "providers",
        lambda self, country: dict(
            country=country, providers=[dict(id=8, name="Fixture")]
        ),
    )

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
            with database.connect() as conn:
                assert "ephemeral" not in str(
                    conn.execute(
                        "SELECT payload FROM recommendation_sessions"
                    ).fetchone()
                )
            restored = PostgresHistory.for_viewer(database, "local").load(run["run_id"])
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
            choice = dict(run_id=run["run_id"], tmdb_id=7)
            assert (await call("choose_movie", run_id=run["run_id"], tmdb_id=90))[
                "code"
            ] == "invalid_selection"
            for _ in range(2):
                assert (await call("choose_movie", **choice))["status"] == "chosen"
            assert (await call("review_choice"))["choice"] == dict(
                **choice, title="Example"
            )
            assert not db.excluded()
            assert (await call("selection_state", run_id=run["run_id"]))["chosen"] == 7
            await call("choose_movie", **choice, dismiss=True)
            assert not db.pending_choice()
            await call("choose_movie", **choice)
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
            assert not history["pending_choice"]
            assert db.selection_state(run["run_id"])["excluded"] == [7]
            assert "retro" not in str(history)
            assert "ephemeral" not in str(history)
            assert history["searches"][0]["movies"][0]["reaction"] == "liked"
            assert (await call("start_recommendation", **query))[
                "code"
            ] == "no_candidates"

    asyncio.run(exercise())


def test_expired_run_and_concurrent_finish(database):
    from secrets import token_urlsafe

    from srs.domain.entities import Session
    from srs.domain.errors import Problem
    from srs.domain.value_objects import Plan

    db = PostgresHistory.for_viewer(database, "local")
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
    with database.connect() as conn:
        conn.execute(
            "UPDATE recommendation_sessions SET expires_at=now() WHERE run_id=%s",
            (run.run_id,),
        )
    with pytest.raises(Problem, match="expired"):
        db.load(run.run_id)


def test_seen_batch_is_atomic_and_preserves_feedback(database, mcp):
    from secrets import token_urlsafe

    from srs.domain.entities import Session
    from srs.domain.value_objects import Aspects, Plan

    db = PostgresHistory.for_viewer(database, "local")
    run = Session(
        session_id=token_urlsafe(10),
        run_id=token_urlsafe(10),
        state="presented",
        request={},
        plan=Plan(),
        pool=[],
        shown=[],
        attribution="",
    )
    with database.connect() as conn:
        conn.execute(
            "TRUNCATE pending_choice, searches, feedback, recommendation_sessions"
        )
    ids = list(range(101, 117))
    db.save(run, None, [dict(tmdb_id=i, title=f"Film {i}") for i in ids])
    db.react(101, "liked", Aspects(appreciated=["quiet"]), run.run_id)

    async def exercise():
        async with fastmcp.Client(mcp) as client:

            async def seen(ids):
                reply = await client.call_tool(
                    "mark_movies_seen", dict(run_id=run.run_id, tmdb_ids=ids)
                )
                return reply.structured_content

            assert (await seen([102, 999]))["code"] == "unknown_movie"
            assert (await seen([102, 102]))["code"] == "invalid_selection"
            assert db.excluded() == {101}
            assert (await seen(ids + [117]))["code"] == "invalid_selection"
            assert await seen(ids) == dict(status="saved", added=15, preserved=1)
            assert (await seen(ids))["added"] == 0
            assert db.excluded() == set(ids)
            assert db.profile()[0][0]["appreciated"] == ["quiet"]
            assert db.profile()[0][0]["reaction"] == "liked"

    asyncio.run(exercise())
    new = run.model_copy(
        update=dict(run_id=token_urlsafe(10), state="assessing", round=2)
    )
    db.save(new, run)
    latest = db.recent()[0]
    assert latest["run_id"] == run.run_id
    assert latest["active_run_id"] == new.run_id
    assert latest["active_state"] == "assessing"


def test_external_feedback_without_fake_search(monkeypatch, database, mcp):
    db = PostgresHistory.for_viewer(database, "local")
    before = db.recent()

    def request(path, params):
        if path == "/search/movie":
            return {
                "results": [
                    {"id": 9998, "title": "Example", "release_date": "2002-01-01"}
                ]
            }
        assert path == "/movie/9998"
        return dict(title="Example", genres=[{"id": 42}])

    monkeypatch.setattr(TmdbCatalog, "request", staticmethod(request))

    async def exercise():
        async with fastmcp.Client(mcp) as client:

            async def record(year, reaction):
                return (
                    await client.call_tool(
                        "record_title_feedback",
                        dict(title="Example", year=year, reaction=reaction),
                    )
                ).structured_content

            assert (await record(2001, "liked"))["code"] == "movie_not_found"
            assert (await record(2002, "liked"))["status"] == "saved"
            await record(2002, "seen")

    asyncio.run(exercise())
    assert db.recent() == before
    assert 9998 in db.excluded()
    assert db.profile()[1][42] == 1
