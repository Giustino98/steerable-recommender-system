import json
import os

import psycopg


def export() -> None:
    user_id = os.getenv("SRS_EXPORT_USER_ID")
    if not user_id and os.getenv("SRS_MODE") != "local":
        raise RuntimeError("Set SRS_EXPORT_USER_ID for one viewer before exporting")
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
        db.execute("SET TRANSACTION READ ONLY")
        if not user_id:
            row = db.execute(
                "SELECT id FROM cinema.users WHERE subject='local'"
            ).fetchone()
            if not row:
                return
            user_id = row[0]
        rows = db.execute(
            """
            SELECT s.round_number, s.request->'discovery', film.rank,
                   film.item->'strategies', film.item->'fit', film.item->'novelty', f.reaction
            FROM cinema.searches s
            CROSS JOIN LATERAL jsonb_array_elements(s.results) WITH ORDINALITY AS film(item,rank)
            JOIN cinema.feedback f ON f.user_id=s.user_id AND f.run_id=s.run_id
                AND f.tmdb_id=(film.item->>'tmdb_id')::bigint
            WHERE s.user_id=%s AND s.round_number IS NOT NULL
            ORDER BY s.sequence,film.rank
        """,
            (int(user_id),),
        )
        for number, discovery, rank, strategies, fit, novelty, reaction in rows:
            print(
                json.dumps(
                    dict(
                        round=number,
                        discovery=discovery,
                        rank=rank,
                        strategies=strategies,
                        fit=fit,
                        novelty=novelty,
                        reaction=reaction,
                    )
                )
            )


if __name__ == "__main__":
    export()
