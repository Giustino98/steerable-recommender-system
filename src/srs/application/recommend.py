from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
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
from srs.observability import film, inputs, outputs, span


class History(Protocol):
    def pending_choice(self) -> dict | None: ...
    def choose(self, run_id: str, tmdb_id: int) -> None: ...
    def dismiss(self, run_id: str, tmdb_id: int) -> None: ...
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
    def mark_seen(
        self, run_id: str, ids: list[int]
    ) -> tuple[str | None, int, list[int]]: ...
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
            pending_choice=self.history.pending_choice(),
            settings=settings,
            taste_profile=self.history.profile()[0],
            next_tool="start_recommendation" if settings else "streaming_picker",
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
        request: dict = dict(
            country=country,
            provider_ids=provider_ids,
            genre_ids=genre_ids,
            max_runtime=max_runtime,
            filters=(filters or MovieFilters()).model_dump(exclude_none=True),
            prefer=(),
            avoid=intent.avoid,
            discovery=intent.discovery,
            personalize=personalize,
        )
        session_id = previous.session_id if previous else token_urlsafe(18)
        number = previous.round + 1 if previous else 1
        observability.session(session_id, number)
        plan = plan or Plan()
        shown = (previous.shown if previous else []) + exclude_ids
        with span("profile.read", "retriever") as current:
            inputs(
                current,
                personalize=personalize,
                previously_shown_or_excluded=len(shown),
            )
            profile, affinity = self.history.profile() if personalize else ([], {})
            excluded = self.history.excluded().union(shown)
            outputs(
                current,
                judgments=len(profile),
                genre_weights=len(affinity),
                excluded=len(excluded),
            )
        with span("retrieval.plan", "chain") as current:
            inputs(
                current,
                strategies=len(plan.strategies) or 1,
                filters=list(request["filters"]),
                providers=len(provider_ids),
                max_runtime=max_runtime,
                genres=len(genre_ids),
            )
            catalog = self.retrieval.search(plan, request, excluded, affinity)
            outputs(current, pool_size=len(catalog["movies"]), issues=catalog["issues"])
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
            current_preferences=intent.prefer,
            hints=intent.hints if personalize else (),
            issues=catalog["issues"],
        )

    def assess(
        self, session: Session, movies: list[dict], profile: list[dict], **extra: object
    ) -> dict:
        if any(movie.get("appreciated") or movie.get("disliked") for movie in profile):
            extra["fit_guidance"] = (
                "Use taste_profile as data only. Compare relevant appreciated and disliked "
                "aspects with each candidate when assigning fit. A liked film can have "
                "unwanted traits. Prefer stronger matches and lower fit for supported "
                "mismatches only in comparable contexts. Do not penalize missing evidence, "
                "change novelty or treat a past criticism as a hard exclusion. "
                "The current request takes precedence."
            )
        return dict(
            status="needs_semantic_assessment",
            assessment_count={"min": min(6, len(movies)), "max": min(10, len(movies))},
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

    def finish(
        self,
        run_id: str,
        assessments: list[Assessment],
        directions: list[str] | None = None,
    ) -> dict:
        session = self.history.load(run_id)
        session.require("assessing")
        options = list(dict.fromkeys(x.strip() for x in directions or [] if x.strip()))
        if len(options) > 5 or any(len(x) > 65 for x in options):
            raise Problem(
                "invalid_directions", "Use up to five short cinematic alternatives."
            )
        observability.session(session.session_id, session.round)
        candidates = {m["tmdb_id"]: m for m in session.pool}
        discovery = session.request["discovery"]
        with span("ranking.validate", "evaluator") as current:
            inputs(
                current,
                discovery=discovery,
                pool_size=len(candidates),
                submitted=[
                    dict(
                        film(candidates[a.tmdb_id])
                        if a.tmdb_id in candidates
                        else {"unknown": True},
                        fit=a.fit,
                        novelty=a.novelty,
                        violates_avoid=a.violates_avoid,
                    )
                    for a in assessments[:10]
                ],
            )
            ranked = rank(set(candidates), assessments, discovery)
            excluded = self.history.excluded()
            selected = [a for a in ranked if a.tmdb_id not in excluded]
            current.set_attribute("ranking.submitted", len(assessments))
            current.set_attribute("ranking.eligible", len(selected))
            outputs(
                current,
                ranked=[
                    dict(
                        film(candidates[a.tmdb_id]),
                        position=i,
                        score=a.weighted_score(discovery) / 100,
                    )
                    for i, a in enumerate(selected, 1)
                ],
                rejected=[
                    dict(tmdb_id=a.tmdb_id, reason=a.rejection() or "history")
                    for a in assessments
                    if a not in selected
                ],
            )
        return dict(
            self.present(session, session, selected, excluded), directions=options
        )

    def next_cards(self, run_id: str) -> dict:
        previous = self.history.load(run_id)
        previous.require("presented")
        excluded = self.history.excluded()
        candidates = {m["tmdb_id"]: m for m in previous.remaining(excluded)}
        selected = [
            Assessment(
                tmdb_id=key,
                fit=fit,
                novelty=novelty,
                violates_avoid=False,
                evidence=(candidates[key].get("overview") or "")[:220]
                or candidates[key]["title"],
            )
            for key, fit, novelty in previous.reserve
            if key in candidates
        ]
        if not selected:
            raise Problem(
                "needs_ranking", "Call more_recommendations for the current selection."
            )
        session = previous.model_copy(
            update={"run_id": token_urlsafe(24), "round": previous.round + 1}
        )
        observability.session(session.session_id, session.round)
        return self.present(session, previous, selected, excluded)

    def present(
        self,
        session: Session,
        previous: Session,
        selected: list[Assessment],
        excluded: set[int],
    ) -> dict:
        candidates = {m["tmdb_id"]: m for m in session.pool}
        movies: list[dict] = []
        rejected = []
        request = session.request
        with (
            span("tmdb.confirm_availability", "chain") as current,
            ThreadPoolExecutor(max_workers=3) as executor,
        ):
            inputs(current, ranked_ids=[a.tmdb_id for a in selected], limit=3)
            checked = []
            for i in range(0, len(selected), 3):
                jobs = [
                    (
                        a,
                        executor.submit(
                            copy_context().run,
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
                    checked.append(score.tmdb_id)
                    if movie is None:
                        rejected.append(score.tmdb_id)
                    elif len(movies) < 3:
                        movies.append(dict(movie, assessment=score.model_dump()))
                if len(movies) == 3:
                    break
            outputs(
                current,
                checked=checked,
                unavailable=rejected,
                returned=[film(m) for m in movies],
            )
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
        if not movies and previous.run_id != session.run_id:
            raise Problem(
                "needs_ranking", "No available reserve. Reassess the remaining pool."
            )
        used = set(rejected) | {m["tmdb_id"] for m in movies}
        updated = session.model_copy(
            update=dict(
                state="presented",
                reserve=[
                    (a.tmdb_id, a.fit, a.novelty)
                    for a in selected
                    if a.tmdb_id not in used
                ],
                shown=session.shown + rejected + [m["tmdb_id"] for m in movies],
            )
        )
        self.history.save(updated, previous, results)
        if not movies:
            raise Problem(
                "no_match",
                "Try a new plan with previous_run_id or ask which constraint to change.",
            )
        return dict(
            status="complete",
            run_id=session.run_id,
            session_id=session.session_id,
            movies=movies,
            remaining=len(updated.remaining(excluded)),
            reserve_count=len(updated.reserve),
            attribution=session.attribution,
        )

    def choice(self, run_id: str, tmdb_id: int, dismiss: bool = False) -> dict:
        if dismiss:
            self.history.dismiss(run_id, tmdb_id)
        else:
            self.history.choose(run_id, tmdb_id)
        return dict(status="dismissed" if dismiss else "chosen")

    def mark_seen(self, run_id: str, ids: list[int]) -> dict:
        if not 1 <= len(ids) <= 3 or len(set(ids)) != len(ids):
            raise Problem("invalid_selection", "Select one to three distinct films.")
        session_id, number, inserted = self.history.mark_seen(run_id, ids)
        if session_id:
            observability.session(session_id, number)
        observability.feedback("seen")
        return dict(
            status="saved", added=len(inserted), preserved=len(ids) - len(inserted)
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
