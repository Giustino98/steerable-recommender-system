from typing import Literal

from pydantic import BaseModel, ConfigDict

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


class Assessment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    tmdb_id: int
    fit: int
    novelty: int
    violates_avoid: bool
    evidence: str


def rank(
    ids: set[int], assessments: list[Assessment], discovery: int
) -> list[Assessment]:
    if len(assessments) != len(ids) or {a.tmdb_id for a in assessments} != ids:
        raise Problem(
            "invalid_candidates",
            "Score every returned ID exactly once, with no extras.",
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
        return (a.fit * (100 - discovery) + a.novelty * discovery, a.fit, -a.tmdb_id)

    eligible = [a for a in assessments if not a.violates_avoid and a.fit >= 50]
    return sorted(eligible, key=score, reverse=True)[:3]
