from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from typing import Protocol

from srs.domain.filters import MovieFilters
from srs.domain.intent import country_code
from srs.domain.recommendations import Problem
from srs.domain.retrieval import Plan, combine, prioritize
from srs.observability import film, inputs, outputs, span


class Catalog(Protocol):
    ATTRIBUTION: str

    def validate_constraints(
        self,
        provider_ids: list[int],
        genre_ids: list[int] | None,
        max_runtime: int | None,
    ) -> None: ...
    def sample(
        self,
        country: str,
        provider_ids: list[int],
        genre_ids: list[int],
        max_runtime: int | None,
        filters: MovieFilters,
        excluded: set[int],
    ) -> list[dict]: ...
    def verify(
        self, item: dict, country: str, provider_ids: list[int], max_runtime: int | None
    ) -> dict | None: ...
    def details(
        self,
        movie: dict,
        country: str,
        provider_ids: list[int],
        max_runtime: int | None,
    ) -> dict | None: ...
    def identify(self, title: str, year: int) -> dict: ...
    def providers(self, country: str) -> dict: ...


def verification_key(item: dict) -> tuple[int, bool, int | None]:
    return item["id"], bool(item.get("similar")), item.get("required_keyword")


class Retrieval:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog

    def search(
        self, plan: Plan, request: dict, excluded: set[int], affinity: dict[int, int]
    ) -> dict:
        shared = MovieFilters(**request["filters"])
        queries = plan.queries(shared)
        country = country_code(request["country"])
        providers = request["provider_ids"]
        genres = request["genre_ids"]
        runtime = request["max_runtime"]
        self.catalog.validate_constraints(providers, genres, runtime)

        def fetch(index: int, query: MovieFilters) -> tuple[list[dict], str | None]:
            with span("tmdb.strategy", "retriever") as current:
                current.set_attribute("strategy.index", index)
                kind = (
                    "similar"
                    if query.similar_to
                    else "keyword"
                    if query.keyword
                    else "discover"
                )
                current.set_attribute("strategy.type", kind)
                inputs(
                    current,
                    index=index,
                    method=kind,
                    filters=list(query.model_dump(exclude_none=True)),
                    limit=50,
                )
                try:
                    items = self.catalog.sample(
                        country, providers, genres, runtime, query, excluded
                    )
                except Problem as exc:
                    if not plan.strategies or not (
                        (
                            exc.code in {"keyword_not_found", "ambiguous_keyword"}
                            and not shared.keyword
                        )
                        or (
                            exc.code in {"movie_not_found", "ambiguous_movie"}
                            and not shared.similar_to
                        )
                    ):
                        raise
                    current.set_attribute("strategy.problem", exc.code)
                    outputs(current, status="unresolved", code=exc.code)
                    return [], exc.code
                current.set_attribute("candidates.sampled", len(items))
                ordered = prioritize(
                    [m for m in items if m["id"] not in excluded], affinity
                )
                outputs(
                    current,
                    sampled=len(items),
                    ordered_ids=[item["id"] for item in ordered],
                )
                return ordered, None

        with ThreadPoolExecutor(max_workers=4) as executor:
            jobs = [
                executor.submit(copy_context().run, fetch, index, q)
                for index, q in enumerate(queries)
            ]
            results = [job.result() for job in jobs]
        groups = [items for items, _ in results]
        issues = [
            {"index": i, "code": code} for i, (_, code) in enumerate(results) if code
        ]
        if issues and len(issues) == len(queries):
            raise Problem(
                "unresolved_plan",
                "Choose exact English keywords or unambiguous seed titles. Preserve all explicit filters.",
            )

        with span("tmdb.verify_pool", "chain") as current:
            inputs(
                current,
                candidates_per_strategy=[len(group) for group in groups],
                target_per_strategy=12,
            )
            verified: dict[tuple[int, bool, int | None], dict | None] = {}
            with ThreadPoolExecutor(max_workers=6) as executor:
                for offset in range(0, 24, 6):
                    batch = {}
                    for group in groups:
                        if (
                            sum(
                                verified.get(verification_key(m)) is not None
                                for m in group
                            )
                            >= 15
                        ):
                            continue
                        for item in group[offset : offset + 6]:
                            key = verification_key(item)
                            if key not in verified and key not in batch:
                                batch[key] = executor.submit(
                                    copy_context().run,
                                    self.catalog.verify,
                                    item,
                                    country,
                                    providers,
                                    runtime,
                                )
                    verified.update({key: task.result() for key, task in batch.items()})
            matches = [
                [
                    movie
                    for item in group
                    if (movie := verified.get(verification_key(item))) is not None
                ]
                for group in groups
            ]
            pool = combine(matches)
            current.set_attribute("candidates.checked", len(verified))
            current.set_attribute(
                "candidates.unavailable_or_filtered",
                sum(m is None for m in verified.values()),
            )
            outputs(
                current,
                checked=len(verified),
                rejected_ids=[key[0] for key, v in verified.items() if v is None],
                pool=[film(m) for m in pool],
            )
            current.set_attribute("pool.size", len(pool))
            current.set_attribute(
                "pool.by_strategy",
                [sum(i in m["strategies"] for m in pool) for i in range(len(groups))],
            )
        return dict(movies=pool, issues=issues, attribution=self.catalog.ATTRIBUTION)
