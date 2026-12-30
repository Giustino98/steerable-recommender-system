from collections import Counter
from collections.abc import Iterable

from srs.domain.value_objects import Feedback


def taste_profile(feedback: Iterable[Feedback]) -> tuple[list[dict], dict[int, int]]:
    affinity: Counter[int] = Counter()
    profile = []
    for item in feedback:
        rated = item.reaction in ("liked", "disliked")
        if rated:
            for genre in item.genre_ids:
                affinity[genre] += 1 if item.reaction == "liked" else -1
        if rated or item.aspects.appreciated or item.aspects.disliked:
            profile.append(
                {
                    "tmdb_id": item.tmdb_id,
                    "title": item.title,
                    "reaction": item.reaction,
                    **item.aspects.model_dump(mode="json", exclude_unset=True),
                }
            )
    return profile[:15], dict(affinity)
