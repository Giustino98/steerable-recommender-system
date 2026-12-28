from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from srs.domain.intent import InvalidInput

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
