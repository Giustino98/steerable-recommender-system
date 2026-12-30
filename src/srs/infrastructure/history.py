import os
from collections import Counter

import psycopg
from psycopg.types.json import Jsonb

from srs.domain.recommendations import Aspects, Problem, Reaction
from srs.domain.retrieval import Session
from srs.observability import inputs, outputs, run_reference, span


def stale() -> Problem:
    return Problem(
        "unknown_run",
        "Session expired, changed or completed. Read movie_history before retrying.",
    )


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
                );
                CREATE TABLE IF NOT EXISTS feedback (
                    tmdb_id bigint PRIMARY KEY,
                    reaction text NOT NULL CHECK (reaction IN ('liked','disliked','seen','skip'))
                );
                ALTER TABLE feedback ADD COLUMN IF NOT EXISTS external_movie jsonb;
                ALTER TABLE feedback ADD COLUMN IF NOT EXISTS aspects jsonb NOT NULL DEFAULT '{}';
                ALTER TABLE feedback ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
                ALTER TABLE feedback ADD COLUMN IF NOT EXISTS run_id text;
                ALTER TABLE searches ADD COLUMN IF NOT EXISTS session_id text;
                ALTER TABLE searches ADD COLUMN IF NOT EXISTS round_number int;
                UPDATE feedback f SET run_id = (
                    SELECT s.run_id FROM searches s
                    WHERE s.results @> jsonb_build_array(jsonb_build_object('tmdb_id',f.tmdb_id))
                    ORDER BY s.sequence DESC LIMIT 1
                ) WHERE f.run_id IS NULL AND f.external_movie IS NULL;
                CREATE TABLE IF NOT EXISTS pending_choice (
                    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                    run_id text NOT NULL,
                    tmdb_id bigint NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_settings (
                    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                    settings jsonb NOT NULL
                );
                CREATE TABLE IF NOT EXISTS recommendation_sessions (
                    session_id text PRIMARY KEY,
                    run_id text NOT NULL UNIQUE,
                    state text NOT NULL CHECK (state IN ('assessing','presented')),
                    payload jsonb NOT NULL,
                    expires_at timestamptz NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_expiry ON recommendation_sessions (expires_at);
            """)

    def connect(self) -> psycopg.Connection:
        return psycopg.connect(self.url, connect_timeout=5)

    def choose(self, run_id: str, tmdb_id: int) -> None:
        with self.connect() as db:
            changed = db.execute(
                """
                INSERT INTO pending_choice(run_id,tmdb_id)
                SELECT run_id,%s FROM searches WHERE run_id=%s AND results @> %s
                AND NOT EXISTS (SELECT 1 FROM feedback WHERE tmdb_id=%s)
                ON CONFLICT(singleton) DO UPDATE SET run_id=excluded.run_id, tmdb_id=excluded.tmdb_id
            """,
                (tmdb_id, run_id, Jsonb([{"tmdb_id": tmdb_id}]), tmdb_id),
            )
            if not changed.rowcount:
                raise Problem(
                    "invalid_selection",
                    "Choose an unwatched movie from this selection.",
                )

    def dismiss(self, run_id: str, tmdb_id: int) -> None:
        with self.connect() as db:
            db.execute(
                "DELETE FROM pending_choice WHERE run_id=%s AND tmdb_id=%s",
                (run_id, tmdb_id),
            )

    def selection_state(self, run_id: str) -> dict:
        with self.connect() as db:
            rows = db.execute(
                """
                SELECT CASE WHEN f.reaction <> 'skip' THEN f.tmdb_id END, p.tmdb_id
                FROM searches s CROSS JOIN LATERAL jsonb_array_elements(s.results) item
                LEFT JOIN feedback f ON f.tmdb_id=(item->>'tmdb_id')::bigint
                LEFT JOIN pending_choice p ON p.run_id=s.run_id AND p.tmdb_id=(item->>'tmdb_id')::bigint
                WHERE s.run_id=%s
            """,
                (run_id,),
            ).fetchall()
        return dict(
            status="selection_state",
            excluded=[r[0] for r in rows if r[0]],
            chosen=next((r[1] for r in rows if r[1]), None),
        )

    def pending_choice(self) -> dict | None:
        with self.connect() as db:
            row = db.execute("""
                SELECT p.run_id,p.tmdb_id,item->>'title' FROM pending_choice p
                JOIN searches s USING(run_id)
                CROSS JOIN LATERAL jsonb_array_elements(s.results) item
                WHERE (item->>'tmdb_id')::bigint=p.tmdb_id
                AND NOT EXISTS (SELECT 1 FROM feedback f WHERE f.tmdb_id=p.tmdb_id)
            """).fetchone()
            return dict(run_id=row[0], tmdb_id=row[1], title=row[2]) if row else None

    def settings(self) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT settings FROM user_settings").fetchone()
            return row[0] if row else None

    def configure(self, settings: dict) -> None:
        with self.connect() as db:
            db.execute(
                """
                INSERT INTO user_settings(settings) VALUES (%s)
                ON CONFLICT (singleton) DO UPDATE SET settings = EXCLUDED.settings
            """,
                (Jsonb(settings),),
            )

    def recent(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT s.request, s.results, s.run_id, s.session_id, a.run_id, a.state
                FROM searches s LEFT JOIN recommendation_sessions a
                    ON a.session_id=s.session_id AND a.expires_at>now()
                ORDER BY s.sequence DESC LIMIT 5
            """).fetchall()
            reactions: dict[int, str] = dict(
                db.execute("SELECT tmdb_id, reaction FROM feedback").fetchall()
            )
        return [
            dict(
                request=request,
                run_id=run_id,
                session_id=session_id,
                active_run_id=active_run_id,
                active_state=active_state,
                movies=[dict(m, reaction=reactions.get(m["tmdb_id"])) for m in movies],
            )
            for request, movies, run_id, session_id, active_run_id, active_state in rows
        ]

    def profile(self) -> tuple[list[dict], dict[int, int]]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT f.tmdb_id, f.reaction, f.aspects, COALESCE(f.external_movie, item)
                FROM feedback f LEFT JOIN searches s ON s.run_id = f.run_id
                LEFT JOIN LATERAL jsonb_array_elements(s.results) item
                    ON (item->>'tmdb_id')::bigint = f.tmdb_id
                WHERE f.external_movie IS NOT NULL OR item IS NOT NULL
                ORDER BY f.updated_at DESC, f.tmdb_id LIMIT 40
            """).fetchall()
        affinity: Counter[int] = Counter()
        profile = []
        for key, reaction, aspects, movie in rows:
            if reaction in ("liked", "disliked"):
                for genre in movie.get("genre_ids", []):
                    affinity[genre] += 1 if reaction == "liked" else -1
            if reaction in ("liked", "disliked") or any(aspects.values()):
                profile.append(
                    dict(
                        tmdb_id=key, title=movie["title"], reaction=reaction, **aspects
                    )
                )
        return profile[:15], dict(affinity)

    def excluded(self) -> set[int]:
        with self.connect() as db:
            return {row[0] for row in db.execute("SELECT tmdb_id FROM feedback")}

    def load(self, run_id: str) -> Session:
        with span("session.load", "retriever") as current:
            inputs(current, run=run_reference(run_id))
            session = self._load(run_id)
            outputs(
                current,
                state=session.state,
                round=session.round,
                pool_size=len(session.pool),
            )
            return session

    def _load(self, run_id: str) -> Session:
        with self.connect() as db:
            row = db.execute(
                """
                SELECT payload FROM recommendation_sessions WHERE run_id = %s AND expires_at > now()
            """,
                (run_id,),
            ).fetchone()
        if not row:
            raise stale()
        return Session.model_validate(row[0])

    def save(
        self,
        session: Session,
        previous: Session | None,
        results: list[dict] | None = None,
    ) -> None:
        with span("session.save", "tool") as current:
            inputs(
                current,
                previous=previous.state if previous else None,
                next_state=session.state,
                round=session.round,
            )
            self._save(session, previous, results)
            outputs(
                current,
                run=run_reference(session.run_id),
                pool_size=len(session.pool),
                results=len(results or []),
            )

    def _save(
        self,
        session: Session,
        previous: Session | None,
        results: list[dict] | None = None,
    ) -> None:
        payload = Jsonb(session.model_dump(mode="json"))
        with self.connect() as db:
            db.execute("DELETE FROM recommendation_sessions WHERE expires_at <= now()")
            if previous is None:
                db.execute(
                    """
                    INSERT INTO recommendation_sessions(session_id, run_id, state, payload, expires_at)
                    VALUES (%s,%s,%s,%s,now() + interval '30 minutes')
                """,
                    (session.session_id, session.run_id, session.state, payload),
                )
            else:
                changed = db.execute(
                    """
                    UPDATE recommendation_sessions
                    SET run_id=%s, state=%s, payload=%s, expires_at=now() + interval '30 minutes'
                    WHERE session_id=%s AND run_id=%s AND state=%s AND expires_at > now()
                """,
                    (
                        session.run_id,
                        session.state,
                        payload,
                        previous.session_id,
                        previous.run_id,
                        previous.state,
                    ),
                )
                if changed.rowcount != 1:
                    raise stale()
            if results is not None:
                db.execute(
                    """
                    INSERT INTO searches(run_id, session_id, round_number, request, results)
                    VALUES (%s,%s,%s,%s,%s)
                """,
                    (
                        session.run_id,
                        session.session_id,
                        session.round,
                        Jsonb(session.request),
                        Jsonb(results),
                    ),
                )

    def mark_seen(
        self, run_id: str, ids: list[int]
    ) -> tuple[str | None, int, list[int]]:
        with self.connect() as db:
            row = db.execute(
                "SELECT session_id, round_number, results FROM searches WHERE run_id=%s",
                (run_id,),
            ).fetchone()
            if not row or not set(ids).issubset({movie["tmdb_id"] for movie in row[2]}):
                raise Problem(
                    "unknown_movie",
                    "Select only films from this completed recommendation.",
                )
            inserted = db.execute(
                """
                INSERT INTO feedback(tmdb_id,reaction,run_id)
                SELECT id, 'seen', %s FROM unnest(%s::bigint[]) AS selected(id) ORDER BY id
                ON CONFLICT (tmdb_id) DO NOTHING RETURNING tmdb_id
            """,
                (run_id, ids),
            ).fetchall()
            db.execute("DELETE FROM pending_choice WHERE tmdb_id=ANY(%s)", (ids,))
            return row[0], row[1] or 1, [r[0] for r in inserted]

    def react(
        self,
        tmdb_id: int,
        reaction: Reaction,
        aspects: Aspects | None,
        run_id: str | None,
        external: dict | None = None,
    ) -> tuple[str | None, int]:
        with self.connect() as db:
            row = db.execute(
                """
                SELECT run_id, session_id, round_number FROM searches WHERE results @> %s
                AND (%s::text IS NULL OR run_id = %s) ORDER BY sequence DESC LIMIT 1
            """,
                (Jsonb([{"tmdb_id": tmdb_id}]), run_id, run_id),
            ).fetchone()
            if (
                not row
                and external
                and external["tmdb_id"] == tmdb_id
                and run_id is None
            ):
                row = (None, None, 1)
            if not row:
                raise Problem(
                    "unknown_movie",
                    "Use the exact ID and run of a completed recommendation.",
                )
            db.execute(
                """
                INSERT INTO feedback(tmdb_id, reaction, aspects, run_id, external_movie)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT (tmdb_id) DO UPDATE SET reaction=EXCLUDED.reaction, external_movie=EXCLUDED.external_movie,
                    aspects=CASE WHEN %s AND feedback.reaction=EXCLUDED.reaction
                        THEN feedback.aspects ELSE EXCLUDED.aspects END,
                    updated_at=now(), run_id=EXCLUDED.run_id
                WHERE EXCLUDED.reaction <> 'seen' OR feedback.reaction = 'seen'
            """,
                (
                    tmdb_id,
                    reaction,
                    Jsonb(aspects.model_dump() if aspects else {}),
                    row[0],
                    Jsonb(external) if external and not row[0] else None,
                    aspects is None,
                ),
            )
            db.execute("DELETE FROM pending_choice WHERE tmdb_id=%s", (tmdb_id,))
            return row[1], row[2] or 1
