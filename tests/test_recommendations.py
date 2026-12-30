import pytest

from srs.application.recommend import Recommendations
from srs.domain.errors import Problem
from srs.domain.ranking import rank
from srs.domain.value_objects import Assessment, Intent

safe = Assessment(
    tmdb_id=1, fit=90, novelty=15, violates_avoid=False, evidence="classic"
)
new = Assessment(
    tmdb_id=2, fit=65, novelty=95, violates_avoid=False, evidence="experimental"
)


def test_steering():
    assert rank({1, 2}, [new, safe], 0) == [safe, new]
    assert rank({1, 2}, [new, safe], 100) == [new, safe]
    assert not rank(
        {1, 2},
        [
            Assessment(
                tmdb_id=1,
                fit=100,
                novelty=100,
                violates_avoid=True,
                evidence="excluded",
            ),
            Assessment(
                tmdb_id=2, fit=49, novelty=100, violates_avoid=False, evidence="weak"
            ),
        ],
        100,
    )
    assert Intent(
        prefer=(), avoid=("horror",), remembered=("Horror", "retro"), discovery=30
    ).hints == ("retro",)


@pytest.mark.parametrize(
    "scores",
    [
        [safe],
        [new, new],
        [
            safe,
            Assessment(
                tmdb_id=3, fit=70, novelty=90, violates_avoid=False, evidence="invented"
            ),
        ],
    ],
)
def test_require_exact_ids(scores):
    with pytest.raises(Problem, match="exactly once"):
        rank({1, 2}, scores, 50)


def test_infra_failure_propagates():
    class Broken:
        def settings(self):
            raise ConnectionError

    with pytest.raises(ConnectionError):
        Recommendations(Broken(), None, None).start(
            "IT",
            [8],
            Intent(prefer=(), avoid=(), remembered=(), discovery=0),
            [],
            None,
            [],
        )


def test_top_subset_and_limits():
    assert (
        rank(
            set(range(1, 49)),
            [safe.model_copy(update={"tmdb_id": i}) for i in range(1, 13)],
            25,
        )[0]
        == safe
    )
    for n in (0, 5, 11, 17):
        with pytest.raises(Problem):
            rank(
                set(range(1, 49)),
                [safe.model_copy(update={"tmdb_id": i}) for i in range(1, n + 1)],
                25,
            )


def test_conflicting_input_preserves_domain_error():
    with pytest.raises(Problem) as exc:
        Intent(prefer=("noir",), avoid=("Noir",), remembered=(), discovery=25)
    assert exc.value.code == "conflict"


def test_profile_uses_explicit_ratings_and_preserves_qualitative_feedback():
    from srs.domain.profile import taste_profile
    from srs.domain.value_objects import Aspects, Feedback

    def feedback(key, reaction, genres, aspects):
        return Feedback(
            tmdb_id=key,
            title=f"Test {key}",
            genre_ids=genres,
            reaction=reaction,
            aspects=aspects,
        )

    judgments, affinity = taste_profile(
        [
            feedback(1, "seen", [7], Aspects()),
            feedback(2, "liked", [1, 2], Aspects(disliked=["ending"])),
            feedback(3, "disliked", [2, 3], Aspects(appreciated=["score"])),
        ]
    )
    assert affinity == {1: 1, 2: 0, 3: -1}
    assert [row["tmdb_id"] for row in judgments] == [2, 3]
    assert judgments[0]["disliked"] == ["ending"]
    assert judgments[1]["appreciated"] == ["score"]
