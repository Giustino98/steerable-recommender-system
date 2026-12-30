from collections import Counter

from srs.domain.errors import Problem
from srs.domain.value_objects import Assessment

MIN_SCORES = 12
MAX_SCORES = 16


def assessment_count(pool_size: int) -> dict[str, int]:
    return {"min": min(MIN_SCORES, pool_size), "max": min(MAX_SCORES, pool_size)}


def rank(
    ids: set[int], assessments: list[Assessment], discovery: int
) -> list[Assessment]:
    bounds = assessment_count(len(ids))
    selected = {a.tmdb_id for a in assessments}
    if not (
        bounds["min"] <= len(assessments) <= bounds["max"]
        and len(selected) == len(assessments)
        and selected <= ids
    ):
        raise Problem(
            "invalid_candidates",
            f"Score {bounds['min']}–{bounds['max']} distinct pool IDs exactly once.",
        )
    for item in assessments:
        if not (0 <= item.fit <= 100 and 0 <= item.novelty <= 100):
            raise Problem("invalid_score", "Use fit and novelty between 0 and 100.")
        if not item.evidence.strip() or len(item.evidence) > 240:
            raise Problem(
                "invalid_evidence",
                "Supply a short justification within 240 characters.",
            )

    def score(a: Assessment) -> tuple[int, int, int]:
        return (a.weighted_score(discovery), a.fit, -a.tmdb_id)

    eligible = [a for a in assessments if a.rejection() is None]
    return sorted(eligible, key=score, reverse=True)


def prioritize(items: list[dict], affinity: dict[int, int]) -> list[dict]:
    counts: Counter[int] = Counter()
    ordered: list[dict] = []

    def score(item: dict) -> tuple[float, int]:
        votes = item.get("vote_count") or 0
        rating = item.get("vote_average") or 0
        quality = (rating * votes + 6 * 200) / (votes + 200)
        genres = item.get("genre_ids", [])
        taste = sum(max(-2, min(2, affinity.get(g, 0))) for g in genres)
        repetition = max((counts[g] for g in genres), default=0)
        return quality + 0.3 * taste - 0.12 * repetition, -item["id"]

    remaining = items.copy()
    while remaining:
        best = max(remaining, key=score)
        counts.update(best.get("genre_ids", []))
        ordered.append(best)
        remaining.remove(best)
    return ordered


def combine(groups: list[list[dict]]) -> list[dict]:
    sources: dict[int, list[int]] = {}
    for index, group in enumerate(groups):
        for movie in group:
            sources.setdefault(movie["tmdb_id"], []).append(index)
    pool: dict[int, dict] = {}
    queues = [iter(group) for group in groups]
    for _ in range(15):
        for queue in queues:
            for movie in queue:
                key = movie["tmdb_id"]
                if key not in pool:
                    pool[key] = dict(movie, strategies=sources[key])
                    if len(pool) == 12 * len(groups):
                        return list(pool.values())
                    break
    return list(pool.values())
