import os

import psycopg
from psycopg.types.json import Jsonb

from srs.domain.recommendations import Reaction


class PostgresHistory:
    def __init__(self) -> None:
        self.url = os.environ["DATABASE_URL"]
        if not self.url:
            raise RuntimeError("DATABASE_URL is required")
        with self.connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS searches (
                    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    run_id text UNIQUE NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT now(),
                    request jsonb NOT NULL,
                    results jsonb NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS feedback (
                    tmdb_id bigint PRIMARY KEY,
                    reaction text NOT NULL CHECK (reaction IN ('liked','disliked','seen','skip'))
                )
            """)

    def connect(self) -> psycopg.Connection:
        return psycopg.connect(self.url, connect_timeout=5)

    def recent(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT request, results FROM searches ORDER BY sequence DESC LIMIT 5
            """).fetchall()
            reactions: dict[int, str] = dict(
                db.execute("SELECT tmdb_id, reaction FROM feedback").fetchall()
            )
        return [
            dict(
                request=request,
                movies=[dict(m, reaction=reactions.get(m["tmdb_id"])) for m in movies],
            )
            for request, movies in rows
        ]

    def excluded(self) -> set[int]:
        with self.connect() as db:
            return {row[0] for row in db.execute("SELECT tmdb_id FROM feedback")}

    def record(self, run_id: str, request: dict, movies: list[dict]) -> None:
        results = [dict(tmdb_id=m["tmdb_id"], title=m["title"]) for m in movies]
        with self.connect() as db:
            db.execute(
                "INSERT INTO searches(run_id, request, results) VALUES (%s, %s, %s)",
                (run_id, Jsonb(request), Jsonb(results)),
            )

    def react(self, tmdb_id: int, reaction: Reaction) -> bool:
        with self.connect() as db:
            cursor = db.execute(
                """
                INSERT INTO feedback(tmdb_id, reaction)
                SELECT %s::bigint, %s::text WHERE EXISTS
                    (SELECT FROM searches WHERE results @> %s)
                ON CONFLICT (tmdb_id) DO UPDATE SET reaction = EXCLUDED.reaction
            """,
                (tmdb_id, reaction, Jsonb([{"tmdb_id": tmdb_id}])),
            )
            return cursor.rowcount == 1
