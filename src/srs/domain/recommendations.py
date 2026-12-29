from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from srs.domain.filters import Name

MIN_SCORES = 12
MAX_SCORES = 16


def assessment_count(pool_size: int) -> dict[str, int]:
    return {"min": min(MIN_SCORES, pool_size), "max": min(MAX_SCORES, pool_size)}


Reaction = Literal["seen", "liked", "disliked", "skip"]


class Problem(Exception):
    def __init__(self, code: str, action: str):
        super().__init__(action)
        self.code = code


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
    model_config = ConfigDict(extra="forbid")
    appreciated: list[Name] = Field(default_factory=list, max_length=6)
    disliked: list[Name] = Field(default_factory=list, max_length=6)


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


def rank(
    ids: set[int], assessments: list[Assessment], discovery: int
) -> list[Assessment]:
    bounds = assessment_count(len(ids))
    selected = {a.tmdb_id for a in assessments}
    if not (
        bounds["min"] <= len(assessments) <= bounds["max"]
        and len(selected) == len(assessments)
        and selected <= ids
    ):
        raise Problem(
            "invalid_candidates",
            f"Score {bounds['min']}–{bounds['max']} distinct pool IDs exactly once.",
        )
    for item in assessments:
        if not (0 <= item.fit <= 100 and 0 <= item.novelty <= 100):
            raise Problem("invalid_score", "Use fit and novelty between 0 and 100.")
        if not item.evidence.strip() or len(item.evidence) > 240:
            raise Problem(
                "invalid_evidence",
                "Supply a short justification within 240 characters.",
            )

    def score(a: Assessment) -> tuple[int, int, int]:
        return (a.weighted_score(discovery), a.fit, -a.tmdb_id)

    eligible = [a for a in assessments if a.rejection() is None]
    return sorted(eligible, key=score, reverse=True)
