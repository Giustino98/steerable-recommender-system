import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from secrets import token_hex

import httpx
import psycopg
import pytest
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.google import GoogleProvider
from psycopg import sql
from psycopg.conninfo import make_conninfo

from srs.adapters.history import PostgresHistory
from srs.domain.entities import Session
from srs.domain.errors import Problem
from srs.domain.value_objects import Plan
from srs.infrastructure.postgres import postgres
from srs.server import build_server

pytestmark = pytest.mark.skipif(
    os.getenv("SRS_TEST_DB") != "yes", reason="Requires disposable Compose database"
)


@pytest.fixture
def isolated_url():
    url = os.environ["DATABASE_URL"]
    name = "test_" + token_hex(8)
    with psycopg.connect(url, autocommit=True) as db:
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            yield make_conninfo(url, dbname=name)
        finally:
            db.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def setup_legacy(url):
    schema = Path(__file__).with_name("fixtures").joinpath("schema_06.sql").read_text()
    with psycopg.connect(url) as db:
        db.execute(schema)
        db.execute("""
            INSERT INTO searches(run_id,request,results,session_id,round_number)
            VALUES ('r','{}','[{"tmdb_id":1,"title":"First"},{"tmdb_id":2,"title":"Next"}]','s',1);
            INSERT INTO user_settings(settings) VALUES ('{"country":"IT"}');
            INSERT INTO feedback(tmdb_id,reaction,run_id) VALUES (1,'liked','r');
            INSERT INTO pending_choice(run_id,tmdb_id) VALUES ('r',2);
            INSERT INTO recommendation_sessions VALUES ('s','r','presented',
                '{"session_id":"s","run_id":"r","state":"presented","request":{},"plan":{},"pool":[],"shown":[],"attribution":"fixture"}',
                now() + interval '30 minutes');
        """)


def test_remote_migration_and_restart(isolated_url):
    setup_legacy(isolated_url)
    with postgres(isolated_url, local=False) as db:
        guest = PostgresHistory.for_viewer(db, "google:other")
        assert guest.recent() == [] and guest.settings() is None
        assert guest.pending_choice() is None and not guest.excluded()
        with pytest.raises(Problem):
            guest.load("r")
        owner = PostgresHistory.for_viewer(db, "google:owner", claim_legacy=True)
        assert owner.pending_choice()["tmdb_id"] == 2
        assert owner.settings() == {"country": "IT"}
        assert owner.load("r").session_id == "s"
        assert owner.profile()[0][0]["reaction"] == "liked"
        assert owner.recent()[0]["movies"][0]["reaction"] == "liked"
        with db.connect() as conn:
            assert conn.execute("SELECT to_regclass('public.feedback')").fetchone() == (
                None,
            )
    with postgres(isolated_url, local=False) as db:
        assert PostgresHistory.for_viewer(db, "google:owner").excluded() == {1}
        assert not PostgresHistory.for_viewer(
            db, "google:third", claim_legacy=True
        ).recent()


def test_migration_rolls_back_ddl_on_invalid_reference(isolated_url):
    setup_legacy(isolated_url)
    with psycopg.connect(isolated_url) as conn:
        conn.execute("UPDATE public.pending_choice SET run_id='missing'")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with postgres(isolated_url, local=False):
            pytest.fail("Migration should have failed")
    with psycopg.connect(isolated_url) as conn:
        assert conn.execute("SELECT reaction FROM public.feedback").fetchone() == (
            "liked",
        )
        assert conn.execute("SELECT to_regclass('cinema.users')").fetchone() == (None,)


def test_local_upgrade_keeps_history(isolated_url):
    setup_legacy(isolated_url)
    with postgres(isolated_url, local=True) as db:
        assert PostgresHistory.for_viewer(db, "local").excluded() == {1}


def test_cross_account_operations_and_concurrent_sign_in(isolated_url):
    with postgres(isolated_url, local=False) as db:
        with ThreadPoolExecutor(max_workers=10) as pool:
            list(
                pool.map(
                    lambda i: PostgresHistory.for_viewer(db, f"google:{i % 2}"),
                    range(10),
                )
            )
        with db.connect() as conn:
            assert conn.execute("SELECT count(*) FROM users").fetchone() == (2,)
        a = PostgresHistory.for_viewer(db, "google:0")
        b = PostgresHistory.for_viewer(db, "google:1")
        a.configure({"country": "IT"})
        b.configure({"country": "FR"})
        assert a.settings() == {"country": "IT"}
        a_session = Session(
            session_id="same",
            run_id="first",
            state="presented",
            request={},
            plan=Plan(),
            pool=[],
            shown=[],
            attribution="fixture",
        )
        films = [{"tmdb_id": 7, "title": "Fixture"}]
        a.save(a_session, None, films)
        a.choose("first", 7)
        b.dismiss("first", 7)
        assert a.pending_choice()["tmdb_id"] == 7
        assert b.pending_choice() is None
        assert b.selection_state("first")["chosen"] is None
        with pytest.raises(Problem):
            b.load("first")
        with pytest.raises(Problem):
            b.save(a_session, a_session, films)
        with pytest.raises(Problem):
            b.choose("first", 7)
        with pytest.raises(Problem):
            b.mark_seen("first", [7])
        with pytest.raises(Problem):
            b.react(7, "disliked", None, "first")
        b.save(a_session, None, films)
        b.choose("first", 7)
        a.react(7, "liked", None, "first")
        assert b.pending_choice()["tmdb_id"] == 7
        assert b.excluded() == set()
        b.react(7, "disliked", None, "first")
        for history, expected in ((a, "liked"), (b, "disliked")):
            assert history.recent()[0]["movies"][0]["reaction"] == expected
            assert history.profile()[0][0]["reaction"] == expected
        with db.connect() as conn:
            conn.execute("DELETE FROM users WHERE subject='google:0'")
        assert b.profile()[0][0]["reaction"] == "disliked"


def test_authenticated_tools_scope_each_request(isolated_url, monkeypatch):
    for name, value in {
        "SRS_MODE": "remote",
        "RENDER_EXTERNAL_URL": "https://movies.example.org",
        "GOOGLE_CLIENT_ID": "test",
        "GOOGLE_CLIENT_SECRET": "test",
        "TMDB_READ_TOKEN": "fixture",
        "GOOGLE_ALLOWED_EMAILS": "first@example.org,second@example.org",
        "JWT_SIGNING_KEY": "a" * 48,
        "DATABASE_URL": isolated_url,
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("LEGACY_OWNER_GMAIL", raising=False)
    monkeypatch.delenv("LEGACY_OWNER_GOOGLE_SUB", raising=False)

    async def verify(self, token):
        return AccessToken(
            token=token,
            client_id=token,
            scopes=["openid", "https://www.googleapis.com/auth/userinfo.email"],
            claims={
                "sub": token,
                "aud": "test",
                "email": token + "@example.org",
                "email_verified": True,
            },
        )

    monkeypatch.setattr(GoogleProvider, "verify_token", verify)
    with postgres(isolated_url, local=False) as db:
        for subject, country in [("first", "IT"), ("second", "FR")]:
            PostgresHistory.for_viewer(db, "google:" + subject).configure(
                {"country": country}
            )

    async def exercise(app):
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="https://movies.example.org",
            ) as client,
        ):

            async def context(subject):
                response = await client.post(
                    "/mcp",
                    headers={
                        "Authorization": "Bearer " + subject,
                        "Accept": "application/json, text/event-stream",
                    },
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "movie_history", "arguments": {}},
                    },
                )
                assert response.status_code == 200
                return response.json()["result"]["structuredContent"]["settings"][
                    "country"
                ]

            assert await asyncio.gather(context("first"), context("second")) == [
                "IT",
                "FR",
            ]

    with build_server() as server:
        asyncio.run(
            exercise(
                server.http_app(path="/mcp", stateless_http=True, json_response=True)
            )
        )
