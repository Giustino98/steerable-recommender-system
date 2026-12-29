from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe
from typing import Protocol

from srs import observability
from srs.application.retrieval import Catalog, Retrieval
from srs.domain.filters import MovieFilters
from srs.domain.intent import country_code
from srs.domain.recommendations import (
    Aspects,
    Assessment,
    Intent,
    Problem,
    Reaction,
    rank,
)
from srs.domain.retrieval import Plan, Session


class History(Protocol):
    def settings(self) -> dict | None: ...
    def configure(self, settings: dict) -> None: ...
    def profile(self) -> tuple[list[dict], dict[int, int]]: ...
    def recent(self) -> list[dict]: ...
    def excluded(self) -> set[int]: ...
    def load(self, run_id: str) -> Session: ...
    def save(
        self,
        session: Session,
        previous: Session | None,
        results: list[dict] | None = None,
    ) -> None: ...
    def react(
        self,
        tmdb_id: int,
        reaction: Reaction,
        aspects: Aspects | None,
        run_id: str | None,
    ) -> tuple[str | None, int]: ...


def compact(movie: dict) -> dict:
    return dict(
        tmdb_id=movie["tmdb_id"],
        title=movie["title"],
        year=(movie.get("release_date") or "")[:4],
        overview=(movie.get("overview") or "")[:280],
        genres=movie["genre_ids"],
        rating=movie.get("rating"),
        votes=movie.get("votes"),
        strategies=movie["strategies"],
        language=movie.get("original_language"),
    )


class Recommendations:
    def __init__(self, history: History, catalog: Catalog):
        self.history = history
        self.catalog = catalog
        self.retrieval = Retrieval(catalog)

    def context(self) -> dict:
        settings = self.history.settings()
        return dict(
            searches=self.history.recent(),
            settings=settings,
            taste_profile=self.history.profile()[0],
            next_tool="start_recommendation" if settings else "configure_streaming",
        )

    def configure(self, country: str, providers: list[dict], ids: list[int]) -> dict:
        self.catalog.validate_constraints(ids, [], None)
        selected = [p for p in providers if p["id"] in ids]
        if len(selected) != len(ids):
            raise Problem(
                "invalid_provider",
                "Select distinct providers from this country's catalog.",
            )
        settings = dict(
            country=country_code(country), provider_ids=ids, providers=selected
        )
        self.history.configure(settings)
        return dict(status="saved", settings=settings, next_tool="start_recommendation")

    def start(
        self,
        country: str | None,
        provider_ids: list[int] | None,
        intent: Intent,
        genre_ids: list[int],
        max_runtime: int | None,
        exclude_ids: list[int],
        filters: MovieFilters | None = None,
        plan: Plan | None = None,
        previous_run_id: str | None = None,
        personalize: bool | None = None,
        replace_constraints: bool = False,
    ) -> dict:
        previous = self.history.load(previous_run_id) if previous_run_id else None
        settings = (previous.request if previous else self.history.settings()) or {}
        country = (
            country_code(country or settings["country"])
            if country or settings
            else None
        )
        if provider_ids is None and country == settings.get("country"):
            provider_ids = settings.get("provider_ids")
        if not country or not provider_ids:
            raise Problem(
                "needs_clarification",
                "Confirm country and subscriptions via configure_streaming or provide them for this request.",
            )
        if previous and not replace_constraints:
            fixed = settings["filters"]
            supplied = filters.model_dump(exclude_none=True) if filters else {}
            if (
                any(k in fixed and fixed[k] != v for k, v in supplied.items())
                or (
                    settings["max_runtime"]
                    and max_runtime
                    and max_runtime > settings["max_runtime"]
                )
                or country != settings["country"]
                or not set(provider_ids).issubset(settings["provider_ids"])
                or (
                    settings["genre_ids"]
                    and not set(genre_ids).issubset(settings["genre_ids"])
                )
            ):
                raise Problem(
                    "constraint_change",
                    "Confirm changed constraints and set replace_constraints=true.",
                )
            filters = MovieFilters(**(fixed | supplied))
            max_runtime = (
                settings["max_runtime"] if max_runtime is None else max_runtime
            )
            genre_ids = genre_ids or settings["genre_ids"]
            intent = Intent(
                prefer=intent.prefer,
                avoid=tuple(dict.fromkeys((*settings["avoid"], *intent.avoid))),
                remembered=intent.remembered,
                discovery=intent.discovery,
            )
        if personalize is None:
            personalize = settings.get("personalize", True)
        request = dict(
            country=country,
            provider_ids=provider_ids,
            genre_ids=genre_ids,
            max_runtime=max_runtime,
            filters=(filters or MovieFilters()).model_dump(exclude_none=True),
            prefer=intent.prefer,
            avoid=intent.avoid,
            discovery=intent.discovery,
            personalize=personalize,
        )
        session_id = previous.session_id if previous else token_urlsafe(18)
        number = previous.round + 1 if previous else 1
        observability.session(session_id, number)
        plan = plan or Plan()
        shown = (previous.shown if previous else []) + exclude_ids
        with observability.span("profile.read"):
            profile, affinity = self.history.profile() if personalize else ([], {})
            excluded = self.history.excluded().union(shown)
        catalog = self.retrieval.search(plan, request, excluded, affinity)
        if not catalog["movies"]:
            raise Problem(
                "no_candidates",
                "No matches in this sample. Try different strategies within the same constraints or ask before changing them.",
            )
        session = Session(
            session_id=session_id,
            run_id=token_urlsafe(24),
            state="assessing",
            request=request,
            plan=plan,
            pool=catalog["movies"],
            shown=shown,
            attribution=catalog["attribution"],
            round=number,
        )
        self.history.save(session, previous)
        return self.assess(
            session,
            session.pool,
            profile,
            hints=intent.hints if personalize else (),
            issues=catalog["issues"],
        )

    def assess(
        self, session: Session, movies: list[dict], profile: list[dict], **extra: object
    ) -> dict:
        return dict(
            status="needs_semantic_assessment",
            run_id=session.run_id,
            session_id=session.session_id,
            request=session.request,
            plan=session.plan.model_dump(exclude_none=True),
            taste_profile=profile,
            candidates=[compact(m) for m in movies],
            attribution=session.attribution,
            next_tool="finish_recommendation",
            **extra,
        )

    def more(self, run_id: str) -> dict:
        previous = self.history.load(run_id)
        previous.require("presented")
        remaining = previous.remaining(self.history.excluded())
        if not remaining:
            raise Problem(
                "pool_exhausted",
                "Call start_recommendation with previous_run_id, same constraints and new strategies.",
            )
        session = previous.model_copy(
            update=dict(
                run_id=token_urlsafe(24),
                state="assessing",
                round=previous.round + 1,
                pool=remaining,
            )
        )
        observability.session(session.session_id, session.round)
        profile = self.history.profile()[0] if session.request["personalize"] else []
        self.history.save(session, previous)
        return self.assess(session, remaining, profile)

    def finish(self, run_id: str, assessments: list[Assessment]) -> dict:
        session = self.history.load(run_id)
        session.require("assessing")
        observability.session(session.session_id, session.round)
        candidates = {m["tmdb_id"]: m for m in session.pool}
        with observability.span("ranking.validate") as current:
            ranked = rank(set(candidates), assessments, session.request["discovery"])
            excluded = self.history.excluded()
            selected = [a for a in ranked if a.tmdb_id not in excluded]
            current.set_attribute("ranking.submitted", len(assessments))
            current.set_attribute("ranking.eligible", len(selected))
            current.set_attribute("ranking.fit", [a.fit for a in assessments])
            current.set_attribute("ranking.novelty", [a.novelty for a in assessments])
        movies: list[dict] = []
        rejected = []
        request = session.request
        with (
            observability.span("tmdb.confirm_availability") as current,
            ThreadPoolExecutor(max_workers=3) as executor,
        ):
            for i in range(0, len(selected), 3):
                jobs = [
                    (
                        a,
                        executor.submit(
                            self.catalog.details,
                            candidates[a.tmdb_id],
                            request["country"],
                            request["provider_ids"],
                            request["max_runtime"],
                        ),
                    )
                    for a in selected[i : i + 3]
                ]
                for score, job in jobs:
                    movie = job.result()
                    if movie is None:
                        rejected.append(score.tmdb_id)
                    elif len(movies) < 3:
                        movies.append(dict(movie, assessment=score.model_dump()))
                if len(movies) == 3:
                    break
            current.set_attribute("ranking.selected", len(movies))
            current.set_attribute(
                "ranking.source_indices",
                [",".join(map(str, m["strategies"])) for m in movies],
            )
            current.set_attribute("ranking.unavailable", len(rejected))
        results = [
            dict(
                tmdb_id=movie["tmdb_id"],
                title=movie["title"],
                genre_ids=movie["genre_ids"],
                strategies=movie["strategies"],
                fit=movie["assessment"]["fit"],
                novelty=movie["assessment"]["novelty"],
            )
            for movie in movies
        ]
        updated = session.model_copy(
            update=dict(
                state="presented",
                shown=session.shown + rejected + [m["tmdb_id"] for m in movies],
            )
        )
        self.history.save(updated, session, results)
        if not movies:
            raise Problem(
                "no_match",
                "Try a new plan with previous_run_id or ask which constraint to change.",
            )
        return dict(
            status="complete",
            run_id=run_id,
            session_id=session.session_id,
            movies=movies,
            remaining=len(updated.remaining(excluded)),
            attribution=session.attribution,
        )

    def feedback(
        self,
        tmdb_id: int,
        reaction: Reaction,
        aspects: Aspects | None = None,
        run_id: str | None = None,
    ) -> dict:
        session_id, number = self.history.react(tmdb_id, reaction, aspects, run_id)
        if session_id:
            observability.session(session_id, number)
        observability.feedback(reaction)
        return dict(status="saved", tmdb_id=tmdb_id, reaction=reaction)
