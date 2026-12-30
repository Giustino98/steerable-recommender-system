from typing import Protocol

from srs.domain.entities import Session
from srs.domain.value_objects import Aspects, MovieFilters, Reaction


class History(Protocol):
    def selection_state(self, run_id: str) -> dict: ...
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
        external: dict | None = None,
    ) -> tuple[str | None, int]: ...


class Catalog(Protocol):
    ATTRIBUTION: str

    def discover(
        self,
        country: str,
        provider_ids: list[int],
        genre_ids: list[int] | None,
        max_runtime: int | None,
        limit: int,
        *,
        filters: MovieFilters | None,
    ) -> dict: ...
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
