import pytest

from srs.application.recommend import Recommendations
from srs.domain.recommendations import Assessment, Intent, Problem, rank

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
        def recent(self):
            raise ConnectionError

    with pytest.raises(ConnectionError):
        Recommendations(Broken(), None).start(
            "IT",
            [8],
            Intent(prefer=(), avoid=(), remembered=(), discovery=0),
            [],
            None,
            [],
        )


def test_expiry():
    now = [0]

    class Empty:
        def recent(self):
            return []

        def excluded(self):
            return set()

    service = Recommendations(
        Empty(),
        lambda *args, **kwargs: dict(
            country="IT", movies=[dict(tmdb_id=1)], attribution="fixture"
        ),
        lambda: now[0],
    )
    run = service.start(
        "IT", [8], Intent(prefer=(), avoid=(), remembered=(), discovery=0), [], None, []
    )
    now[0] = 1800
    with pytest.raises(Problem, match="expired"):
        service.finish(run["run_id"], [safe])


def test_conflicting_input_preserves_domain_error():
    with pytest.raises(Problem) as exc:
        Intent(prefer=("noir",), avoid=("Noir",), remembered=(), discovery=25)
    assert exc.value.code == "conflict"
