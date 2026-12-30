from typing import Literal

from pydantic import BaseModel, Field

from srs.domain.errors import Problem
from srs.domain.value_objects import Plan


class Session(BaseModel):
    session_id: str
    run_id: str
    state: Literal["assessing", "presented"]
    request: dict
    plan: Plan
    pool: list[dict]
    shown: list[int]
    attribution: str
    round: int = 1
    expanded: bool = False
    assessed: list[int] = Field(default_factory=list)

    def require(self, state: str) -> None:
        if self.state != state:
            raise Problem(
                "unknown_run", "Check movie_history before continuing this session."
            )

    def remaining(self, excluded: set[int]) -> list[dict]:
        blocked = excluded.union(self.shown, self.assessed)
        return [movie for movie in self.pool if movie["tmdb_id"] not in blocked]
