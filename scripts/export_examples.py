import json
import os

import psycopg


def export() -> None:
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
        db.execute("SET TRANSACTION READ ONLY")
        rows = db.execute("""
            SELECT s.round_number, s.request->'discovery', film.rank,
                   film.item->'strategies', film.item->'fit', film.item->'novelty', f.reaction
            FROM searches s
            CROSS JOIN LATERAL jsonb_array_elements(s.results) WITH ORDINALITY AS film(item,rank)
            JOIN feedback f ON f.run_id=s.run_id AND f.tmdb_id=(film.item->>'tmdb_id')::bigint
            WHERE s.round_number IS NOT NULL
            ORDER BY s.sequence,film.rank
        """)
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
