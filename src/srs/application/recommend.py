from collections.abc import Callable
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from typing import Protocol

from pydantic import BaseModel

from srs.domain.filters import MovieFilters
from srs.domain.recommendations import Assessment, Intent, Problem, Reaction, rank


class History(Protocol):
    def recent(self) -> list[dict]: ...
    def excluded(self) -> set[int]: ...
    def record(self, run_id: str, request: dict, movies: list[dict]) -> None: ...
    def react(self, tmdb_id: int, reaction: Reaction) -> bool: ...


class Search(BaseModel, frozen=True):
    created: float
    request: dict
    candidates: dict[int, dict]
    attribution: str


class Recommendations:
    def __init__(
        self,
        history: History,
        discover: Callable[..., dict],
        clock: Callable[[], float] = monotonic,
    ):
        self.history = history
        self.discover = discover
        self.clock = clock
        self.pending: dict[str, Search] = {}
        self.lock = Lock()

    def start(
        self,
        country: str,
        provider_ids: list[int],
        intent: Intent,
        genre_ids: list[int],
        max_runtime: int | None,
        exclude_ids: list[int],
        filters: MovieFilters | None = None,
    ) -> dict:
        if not country or not provider_ids:
            raise Problem(
                "needs_clarification",
                "Ask for country and subscriptions, then resolve provider IDs.",
            )
        filters = filters or MovieFilters()
        filters.validate_query()
        history = self.history.recent()
        excluded = self.history.excluded().union(exclude_ids)
        catalog = self.discover(
            country,
            provider_ids,
            genre_ids,
            max_runtime,
            exclude_ids=excluded,
            filters=filters,
        )
        movies = {
            m["tmdb_id"]: m for m in catalog["movies"] if m["tmdb_id"] not in excluded
        }
        request = dict(
            country=catalog["country"],
            filters=filters.model_dump(exclude_none=True),
            provider_ids=provider_ids,
            genre_ids=genre_ids,
            max_runtime=max_runtime,
            prefer=intent.prefer,
            avoid=intent.avoid,
            discovery=intent.discovery,
        )
        run_id = token_urlsafe(24)
        if not movies:
            self.history.record(run_id, request, [])
            raise Problem(
                "no_candidates",
                "No match in the sampled catalog. Ask before changing any filter. Never substitute another director.",
            )
        with self.lock:
            self.expire()
            if len(self.pending) >= 100:
                raise Problem(
                    "too_many_searches", "Finish an open search or wait 30 minutes."
                )
            self.pending[run_id] = Search(
                created=self.clock(),
                request=request,
                candidates=movies,
                attribution=catalog["attribution"],
            )
        return dict(
            status="needs_semantic_assessment",
            run_id=run_id,
            request=request,
            hints=intent.hints,
            history=history,
            candidates=list(movies.values()),
            attribution=catalog["attribution"],
            next_tool="finish_recommendation",
        )

    def expire(self) -> None:
        now = self.clock()
        self.pending = {
            key: value
            for key, value in self.pending.items()
            if now - value.created < 1800
        }

    def finish(self, run_id: str, assessments: list[Assessment]) -> dict:
        with self.lock:
            self.expire()
            search = self.pending.get(run_id)
            if search is None:
                raise Problem(
                    "unknown_run",
                    "Search expired or completed. Check history before restarting.",
                )
            ranked = rank(
                set(search.candidates), assessments, search.request["discovery"]
            )
            excluded = self.history.excluded()
            movies = [
                dict(search.candidates[a.tmdb_id], assessment=a.model_dump())
                for a in ranked
                if a.tmdb_id not in excluded
            ]
            self.history.record(run_id, search.request, movies)
            del self.pending[run_id]
        if not movies:
            raise Problem(
                "no_match", "Ask which requirement to change before starting again."
            )
        return dict(status="complete", movies=movies, attribution=search.attribution)

    def feedback(self, tmdb_id: int, reaction: Reaction) -> dict:
        if not self.history.react(tmdb_id, reaction):
            raise Problem("unknown_movie", "Use an ID from a completed recommendation.")
        return dict(status="saved", tmdb_id=tmdb_id, reaction=reaction)
