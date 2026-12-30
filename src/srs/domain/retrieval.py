from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from srs.domain.filters import MovieFilters, Name, Year
from srs.domain.intent import InvalidInput
from srs.domain.recommendations import Problem


class Strategy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    keyword: Name | None = None
    similar_to: Name | None = None
    similar_year: Year | None = None

    def apply(self, filters: MovieFilters) -> MovieFilters:
        if bool(self.keyword) == bool(self.similar_to):
            raise InvalidInput(
                "Choose one keyword or one similar_to seed per strategy."
            )
        fields = self.model_dump(exclude_none=True)
        if any(getattr(filters, key) is not None for key in fields):
            raise InvalidInput("Keep shared constraints separate from strategy fields.")
        result = filters.model_copy(update=fields)
        result.validate_query()
        return result


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategies: list[Strategy] = Field(default_factory=list, max_length=4)

    def queries(self, filters: MovieFilters) -> list[MovieFilters]:
        filters.validate_query()
        queries = [strategy.apply(filters) for strategy in self.strategies]
        if len(set(queries)) != len(queries):
            raise InvalidInput("Choose distinct strategies.")
        return queries or [filters]


class Session(BaseModel):
    session_id: str
    run_id: str
    state: Literal["assessing", "presented"]
    request: dict
    plan: Plan
    pool: list[dict]
    shown: list[int]
    attribution: str
    round: int = 1
    expanded: bool = False
    assessed: list[int] = Field(default_factory=list)

    def require(self, state: str) -> None:
        if self.state != state:
            raise Problem(
                "unknown_run", "Check movie_history before continuing this session."
            )

    def remaining(self, excluded: set[int]) -> list[dict]:
        blocked = excluded.union(self.shown, self.assessed)
        return [movie for movie in self.pool if movie["tmdb_id"] not in blocked]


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
