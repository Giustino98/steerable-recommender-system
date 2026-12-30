from collections.abc import Generator
from contextlib import contextmanager
from importlib.resources import files

import psycopg
from psycopg import sql
from psycopg_pool import ConnectionPool


class Postgres:
    def __init__(self, pool: ConnectionPool):
        self._pool = pool

    def initialize(self, *, local: bool) -> None:
        with self._pool.connection() as db:
            db.execute("SELECT pg_advisory_xact_lock(72841951)")
            db.execute("CREATE SCHEMA IF NOT EXISTS cinema")
            db.execute("SET LOCAL search_path TO cinema")
            existing = db.execute(
                "SELECT to_regclass('cinema.users'), to_regclass('public.searches')"
            ).fetchone()
            if existing is None:
                raise RuntimeError("Cannot determine schema version")
            users, legacy = existing
            if users is not None:
                return
            if legacy is None:
                self._script(db, "schema.sql")
                return
            self._script(db, "migrate.sql")
            if local:
                db.execute("UPDATE users SET subject='local' WHERE subject='legacy'")

    @staticmethod
    def _script(db: psycopg.Connection, name: str) -> None:
        source = files("srs.infrastructure").joinpath(name).read_text(encoding="utf-8")
        db.execute(sql.SQL(source))

    @contextmanager
    def connect(self) -> Generator[psycopg.Connection, None, None]:
        with self._pool.connection() as db:
            db.execute("SET LOCAL search_path TO cinema")
            yield db


@contextmanager
def postgres(url: str, *, local: bool) -> Generator[Postgres, None, None]:
    if not url.strip():
        raise RuntimeError("DATABASE_URL is required")
    with ConnectionPool(
        url,
        min_size=0,
        max_size=8,
        max_idle=60,
        timeout=8,
        kwargs={"connect_timeout": 5},
        check=ConnectionPool.check_connection,
    ) as pool:
        db = Postgres(pool)
        db.initialize(local=local)
        yield db
