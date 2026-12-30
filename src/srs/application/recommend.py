from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from secrets import token_urlsafe

from srs.adapters.contracts import Catalog, History
from srs.application.retrieval import Retrieval
from srs.domain.constraints import country_code, validate_constraints
from srs.domain.entities import Session
from srs.domain.errors import Problem
from srs.domain.ranking import MAX_SCORES, assessment_count, rank
from srs.domain.value_objects import (
    Aspects,
    Assessment,
    Intent,
    MovieFilters,
    Plan,
    Reaction,
)
from srs.infrastructure import observability
from srs.infrastructure.observability import film, inputs, outputs, span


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
        self._history = history
        self._catalog = catalog
        self._retrieval = Retrieval(catalog)

    def context(self) -> dict:
        settings = self._history.settings()
        return dict(
            searches=self._history.recent(),
            pending_choice=self._history.pending_choice(),
            settings=settings,
            taste_profile=self._history.profile()[0],
            next_tool="start_recommendation" if settings else "streaming_picker",
        )

    def providers(self, country: str) -> dict:
        return self._catalog.providers(country)

    def streaming_options(self, country: str, provider_ids: list[int] | None) -> dict:
        catalog = self.providers(country)
        settings = self._history.settings() or {}
        saved = (
            settings.get("provider_ids", [])
            if settings.get("country") == catalog["country"]
            else []
        )
        return dict(
            status="platforms",
            country=catalog["country"],
            providers=catalog["providers"],
            selected=saved if provider_ids is None else provider_ids,
        )

    def discover(
        self,
        country: str,
        provider_ids: list[int],
        genre_ids: list[int] | None,
        max_runtime: int | None,
        limit: int,
        filters: MovieFilters | None,
    ) -> dict:
        return self._catalog.discover(
            country, provider_ids, genre_ids, max_runtime, limit, filters=filters
        )

    def selection_state(self, run_id: str) -> dict:
        return self._history.selection_state(run_id)

    def review_choice(self) -> dict:
        return dict(status="review", choice=self._history.pending_choice())

    def configure(self, country: str, providers: list[dict], ids: list[int]) -> dict:
        validate_constraints(ids, [], None)
        selected = [p for p in providers if p["id"] in ids]
        if len(selected) != len(ids):
            raise Problem(
                "invalid_provider",
                "Select distinct providers from this country's catalog.",
            )
        settings = dict(
            country=country_code(country), provider_ids=ids, providers=selected
        )
        self._history.configure(settings)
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
        previous = self._history.load(previous_run_id) if previous_run_id else None
        settings = (previous.request if previous else self._history.settings()) or {}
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
            profile, affinity = self._history.profile() if personalize else ([], {})
            excluded = self._history.excluded().union(shown)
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
            catalog = self._retrieval.search(plan, request, excluded, affinity)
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
        self._history.save(session, previous)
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
        recent = (
            {
                movie["tmdb_id"]
                for search in self._history.recent()
                for movie in search["movies"]
            }
            if session.request["personalize"]
            else set()
        )
        return dict(
            status="needs_semantic_assessment",
            target=10,
            recently_suggested=[m["tmdb_id"] for m in movies if m["tmdb_id"] in recent],
            can_expand=not session.expanded,
            guidance=(
                "If fewer than ten strong matches, call expand_recommendation once with new complementary strategies BEFORE finishing. Keep exact hard constraints."
                if not session.expanded
                else "Finish now with the best available matches."
            ),
            assessment_count=assessment_count(len(movies)),
            run_id=session.run_id,
            session_id=session.session_id,
            request=session.request,
            plan=session.plan.model_dump(mode="json", exclude_none=True),
            taste_profile=profile,
            candidates=[compact(m) for m in movies],
            attribution=session.attribution,
            next_tool="expand_recommendation"
            if len(movies) < 10 and not session.expanded
            else "finish_recommendation",
            **extra,
        )

    def expand(self, run_id: str, plan: Plan) -> dict:
        previous = self._history.load(run_id)
        previous.require("assessing")
        if previous.expanded:
            raise Problem("already_expanded", "Finish the current pool now.")
        if not plan.strategies or plan == previous.plan:
            raise Problem("invalid_plan", "Supply complementary strategies.")
        observability.session(previous.session_id, previous.round)
        profile, affinity = (
            self._history.profile() if previous.request["personalize"] else ([], {})
        )
        blocked = self._history.excluded().union(previous.shown, previous.assessed)
        pool = previous.remaining(blocked)
        blocked.update(m["tmdb_id"] for m in pool)
        with span("retrieval.expand", "chain") as current:
            try:
                result = self._retrieval.search(
                    plan, previous.request, blocked, affinity
                )
            except Problem as exc:
                if exc.code != "unresolved_plan":
                    raise
                result = dict(movies=[], issues=[dict(code=exc.code)])
            extra = result["movies"][: min(24, 72 - len(pool))]
            outputs(current, retained=len(pool), added=len(extra))
        session = previous.model_copy(
            update=dict(
                run_id=token_urlsafe(24), expanded=True, pool=pool + extra, plan=plan
            )
        )
        self._history.save(session, previous)
        return self.assess(session, session.pool, profile, issues=result["issues"])

    def more(self, run_id: str) -> dict:
        previous = self._history.load(run_id)
        previous.require("presented")
        remaining = previous.remaining(self._history.excluded())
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
                expanded=False,
            )
        )
        observability.session(session.session_id, session.round)
        profile = self._history.profile()[0] if session.request["personalize"] else []
        self._history.save(session, previous)
        return self.assess(session, remaining, profile)

    def finish(
        self,
        run_id: str,
        assessments: list[Assessment],
        directions: list[str] | None = None,
    ) -> dict:
        session = self._history.load(run_id)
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
                    for a in assessments[:MAX_SCORES]
                ],
            )
            ranked = rank(set(candidates), assessments, discovery)
            excluded = self._history.excluded()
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
            self.present(session, selected, excluded, assessments), directions=options
        )

    def present(
        self,
        session: Session,
        selected: list[Assessment],
        excluded: set[int],
        assessments: list[Assessment],
    ) -> dict:
        candidates = {m["tmdb_id"]: m for m in session.pool}
        movies: list[dict] = []
        rejected = []
        request = session.request
        with (
            span("tmdb.confirm_availability", "chain") as current,
            ThreadPoolExecutor(max_workers=6) as executor,
        ):
            checked = [a.tmdb_id for a in selected]
            inputs(current, ranked_ids=checked, limit=MAX_SCORES)
            jobs = [
                executor.submit(
                    copy_context().run,
                    self._catalog.details,
                    candidates[a.tmdb_id],
                    request["country"],
                    request["provider_ids"],
                    request["max_runtime"],
                )
                for a in selected
            ]
            for score, job in zip(selected, jobs, strict=True):
                movie = job.result()
                if movie is None:
                    rejected.append(score.tmdb_id)
                else:
                    movies.append(dict(movie, assessment=score.model_dump()))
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
        updated = session.model_copy(
            update=dict(
                state="presented",
                shown=session.shown + checked,
                assessed=session.assessed + [a.tmdb_id for a in assessments],
            )
        )
        self._history.save(updated, session, results)
        if not movies:
            raise Problem(
                "no_match",
                "Try a new plan with previous_run_id or ask which constraint to change.",
            )
        return dict(
            status="complete",
            run_id=session.run_id,
            session_id=session.session_id,
            movies=movies[:3],
            additional_movies=movies[3:],
            deck_size=len(movies),
            below_target=len(movies) < 10,
            remaining=len(updated.remaining(excluded)),
            attribution=session.attribution,
        )

    def choice(self, run_id: str, tmdb_id: int, dismiss: bool = False) -> dict:
        if dismiss:
            self._history.dismiss(run_id, tmdb_id)
        else:
            self._history.choose(run_id, tmdb_id)
        return dict(status="dismissed" if dismiss else "chosen")

    def mark_seen(self, run_id: str, ids: list[int]) -> dict:
        if not 1 <= len(ids) <= MAX_SCORES or len(set(ids)) != len(ids):
            raise Problem("invalid_selection", f"Select 1–{MAX_SCORES} distinct films.")
        session_id, number, inserted = self._history.mark_seen(run_id, ids)
        if session_id:
            observability.session(session_id, number)
        observability.feedback("seen")
        return dict(
            status="saved", added=len(inserted), preserved=len(ids) - len(inserted)
        )

    def feedback_by_title(
        self, title: str, year: int, reaction: Reaction, aspects: Aspects | None
    ) -> dict:
        movie = self._catalog.identify(title, year)
        self._history.react(movie["tmdb_id"], reaction, aspects, None, external=movie)
        observability.feedback(reaction)
        return dict(status="saved", title=movie["title"], reaction=reaction)

    def feedback(
        self,
        tmdb_id: int,
        reaction: Reaction,
        aspects: Aspects | None = None,
        run_id: str | None = None,
    ) -> dict:
        session_id, number = self._history.react(tmdb_id, reaction, aspects, run_id)
        if session_id:
            observability.session(session_id, number)
        observability.feedback(reaction)
        return dict(status="saved", tmdb_id=tmdb_id, reaction=reaction)
