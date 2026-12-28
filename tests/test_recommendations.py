import pytest

from srs.application.recommend import Recommendations
from srs.domain.recommendations import Assessment, Intent, Problem, rank

safe = Assessment(1, 90, 15, False, "classic")
new = Assessment(2, 65, 95, False, "experimental")


def test_steering():
    assert rank({1, 2}, [new, safe], 0) == [safe, new]
    assert rank({1, 2}, [new, safe], 100) == [new, safe]
    assert not rank(
        {1, 2},
        [
            Assessment(1, 100, 100, True, "excluded"),
            Assessment(2, 49, 100, False, "weak"),
        ],
        100,
    )
    assert Intent((), ("horror",), ("Horror", "retro"), 30).hints == ("retro",)


@pytest.mark.parametrize(
    "scores", [[safe], [new, new], [safe, Assessment(3, 70, 90, False, "invented")]]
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
            "IT", [8], Intent((), (), (), 0), [], None, []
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
    run = service.start("IT", [8], Intent((), (), (), 0), [], None, [])
    now[0] = 1800
    with pytest.raises(Problem, match="expired"):
        service.finish(run["run_id"], [safe])
