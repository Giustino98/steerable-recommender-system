from importlib.resources import files

import psycopg
from psycopg import sql


class Postgres:
    def __init__(self, url: str) -> None:
        if not url.strip():
            raise RuntimeError("DATABASE_URL is required")
        self._url = url

    def connect(self) -> psycopg.Connection:
        return psycopg.connect(self._url, connect_timeout=5)

    def initialize(self) -> None:
        schema = (
            files("srs.infrastructure")
            .joinpath("schema.sql")
            .read_text(encoding="utf-8")
        )
        with self.connect() as db:
            db.execute(sql.SQL(schema))
