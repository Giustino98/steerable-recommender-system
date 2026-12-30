from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from srs.domain.errors import InvalidInput, Problem

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
Year = Annotated[int, Field(ge=1870, le=2100)]


class MovieFilters(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    director: Name | None = None
    actor: Name | None = None
    year_from: Year | None = None
    year_to: Year | None = None
    min_rating: float | None = Field(default=None, ge=0, le=10)
    min_votes: int | None = Field(default=None, ge=0)
    original_language: str | None = Field(default=None, pattern="^[a-z]{2}$")
    keyword: Name | None = None
    similar_to: Name | None = None
    similar_year: Year | None = None

    def validate_query(self) -> None:
        if self.year_from and self.year_to and self.year_from > self.year_to:
            raise InvalidInput("year_from must be at most year_to.")
        if self.similar_year and not self.similar_to:
            raise InvalidInput(
                "Provide the movie title in similar_to or omit similar_year."
            )


Reaction = Literal["seen", "liked", "disliked", "skip"]


class Intent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    prefer: tuple[str, ...]
    avoid: tuple[str, ...]
    remembered: tuple[str, ...]
    discovery: int

    def model_post_init(self, context: object) -> None:
        for group in (self.prefer, self.avoid, self.remembered):
            if len(group) > 8 or any(not tag.strip() or len(tag) > 60 for tag in group):
                raise Problem(
                    "invalid_tags", "Use up to eight short film descriptors per list."
                )
        if not 0 <= self.discovery <= 100:
            raise Problem("invalid_discovery", "Choose discovery between 0 and 100.")
        blocked = {tag.strip().casefold() for tag in self.avoid}
        if any(tag.strip().casefold() in blocked for tag in self.prefer):
            raise Problem("conflict", "Ask which conflicting preference to keep.")

    @property
    def hints(self) -> tuple[str, ...]:
        explicit = {tag.strip().casefold() for tag in self.prefer + self.avoid}
        return tuple(
            tag for tag in self.remembered if tag.strip().casefold() not in explicit
        )


class Aspects(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    appreciated: tuple[Name, ...] = Field(default_factory=tuple, max_length=6)
    disliked: tuple[Name, ...] = Field(default_factory=tuple, max_length=6)


class Feedback(BaseModel):
    model_config = ConfigDict(frozen=True)
    tmdb_id: int
    title: str
    genre_ids: tuple[int, ...]
    reaction: Reaction
    aspects: Aspects


class Assessment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    tmdb_id: int
    fit: int
    novelty: int
    violates_avoid: bool
    evidence: str

    def weighted_score(self, discovery: int) -> int:
        return self.fit * (100 - discovery) + self.novelty * discovery

    def rejection(self) -> str | None:
        if self.violates_avoid:
            return "violates_avoid"
        if self.fit < 50:
            return "low_fit"
        return None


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
    model_config = ConfigDict(frozen=True, extra="forbid")
    strategies: tuple[Strategy, ...] = Field(default_factory=tuple, max_length=4)

    def queries(self, filters: MovieFilters) -> list[MovieFilters]:
        filters.validate_query()
        queries = [strategy.apply(filters) for strategy in self.strategies]
        if len(set(queries)) != len(queries):
            raise InvalidInput("Choose distinct strategies.")
        return queries or [filters]
