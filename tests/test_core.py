import pytest

from srs.domain.constraints import country_code
from srs.presentation.probe import context_probe


def test_probe_exact_echo():
    result = context_probe(["identità"], "contemplativo", 35, 100)
    assert result["received"] == {
        "themes": ["identità"],
        "tone": "contemplativo",
        "discovery": 35,
        "max_runtime": 100,
    }


def test_unknown_stays_unknown():
    assert context_probe([])["received"] == {
        "themes": [],
        "tone": None,
        "discovery": None,
        "max_runtime": None,
    }


@pytest.mark.parametrize(
    "kwargs",
    [
        {"themes": ["x" * 61]},
        {"themes": [], "discovery": 101},
        {"themes": [], "max_runtime": 0},
    ],
)
def test_invalid_probe(kwargs):
    with pytest.raises(ValueError):
        context_probe(**kwargs)


def test_country():
    assert country_code("it") == "IT"
    with pytest.raises(ValueError):
        country_code("Italy")
