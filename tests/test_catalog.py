import pytest

from srs.adapters.tmdb import TmdbCatalog
from srs.domain.errors import Problem
from srs.domain.value_objects import MovieFilters


@pytest.fixture
def catalog():
    return TmdbCatalog(None, "")


def test_no_token(catalog):
    with pytest.raises(RuntimeError, match="TMDB_READ_TOKEN"):
        catalog.providers()


def test_providers(catalog, monkeypatch):
    def fake(path, params):
        assert path == "/watch/providers/movie"
        assert params["watch_region"] == "IT"
        return {"results": [{"provider_id": 8, "provider_name": "Test provider"}]}

    monkeypatch.setattr(catalog, "request", fake)
    assert catalog.providers()["providers"] == [{"id": 8, "name": "Test provider"}]


def test_discover_filters_and_verifies(catalog, monkeypatch):
    def fake(path, params):
        if path == "/discover/movie":
            assert params["watch_region"] == "IT"
            assert params["with_watch_providers"] == "8|9"
            assert params["with_watch_monetization_types"] == "flatrate"
            assert params["with_runtime.lte"] == 100
            return {
                "results": [
                    {"id": 1, "title": "Fixture A"},
                    {"id": 2, "title": "Fixture B"},
                ]
            }
        p = {"provider_id": 8, "provider_name": "Test provider"}
        return {
            "results": {
                "IT": {"flatrate": [p]}
                if path.endswith("1/watch/providers")
                else {"rent": [p]}
            }
        }

    monkeypatch.setattr(catalog, "request", fake)
    result = catalog.discover("IT", [8, 9], max_runtime=100)
    assert [m["tmdb_id"] for m in result["movies"]] == [1]


def test_empty_providers(catalog):
    with pytest.raises(ValueError):
        catalog.discover("IT", [])


def test_director_and_actor_are_hard_constraints(catalog, monkeypatch):
    filters = MovieFilters(
        director="Paul Thomas Anderson",
        actor="Fixture Actor",
        keyword="oil",
        year_from=1990,
        year_to=2020,
        min_rating=7.5,
        min_votes=100,
        original_language="en",
    )

    def fake(path, params):
        if path == "/search/person":
            return {
                "results": [
                    {"id": 11, "name": "Paul Thomas Anderson"},
                    {"id": 12, "name": "Fixture Actor"},
                ]
            }
        if path == "/person/11/movie_credits":
            return {
                "crew": [
                    {"id": 1, "job": "Producer"},
                    {"id": 2, "job": "Director"},
                    {"id": 3, "job": "Director"},
                ]
            }
        if path == "/person/12/movie_credits":
            return {"cast": [{"id": 1}, {"id": 3}]}
        if path == "/search/keyword":
            return {"results": [{"id": 99, "name": "oil"}]}
        if path == "/discover/movie":
            assert params["with_crew"] == 11 and params["with_cast"] == 12
            assert (
                params["with_keywords"] == 99
                and params["with_original_language"] == "en"
            )
            assert params["vote_average.gte"] == 7.5 and params["vote_count.gte"] == 100
            assert params["primary_release_date.gte"] == "1990-01-01"
            assert params["primary_release_date.lte"] == "2020-12-31"
            ids = [1, 2] if params["page"] == 1 else [3, 3]
            return {
                "total_pages": 2,
                "results": [{"id": i, "title": "Fixture"} for i in ids],
            }
        assert path == "/movie/3/watch/providers"
        return {
            "results": {
                "IT": {"flatrate": [{"provider_id": 8, "provider_name": "Fixture"}]}
            }
        }

    monkeypatch.setattr(catalog, "request", fake)
    result = catalog.discover("IT", [8], filters=filters)
    assert [m["tmdb_id"] for m in result["movies"]] == [3]


@pytest.mark.parametrize(
    "names,code",
    [
        (["Paul W. S. Anderson"], "person_not_found"),
        (["Paul Thomas Anderson"] * 2, "ambiguous_person"),
    ],
)
def test_unresolved_names_never_broaden_search(catalog, monkeypatch, names, code):
    def fake(path, params):
        assert path == "/search/person"
        return {"results": [{"id": i, "name": n} for i, n in enumerate(names)]}

    monkeypatch.setattr(catalog, "request", fake)
    with pytest.raises(Problem) as exc:
        catalog.discover(
            "IT", [8], filters=MovieFilters(director="Paul Thomas Anderson")
        )
    assert exc.value.code == code


def test_similar_checks_seed_year_and_filters(catalog, monkeypatch):
    def fake(path, params):
        if path == "/search/movie":
            assert params["primary_release_year"] == 1999
            return {
                "results": [
                    {"id": 1, "title": "Example", "release_date": "1999-01-01"},
                    {"id": 90, "title": "Example", "release_date": "1980-01-01"},
                ]
            }
        if path == "/movie/1/similar":
            return {
                "results": [
                    dict(
                        id=i,
                        title="Test",
                        genre_ids=[12],
                        vote_average=7,
                        vote_count=180,
                        release_date="2000-02-02",
                        original_language="en",
                    )
                    for i in [1, 2, 3, 4]
                ]
            }
        if path.endswith("/watch/providers"):
            assert path.split("/")[2] in ["3", "4"]
            return {
                "results": {
                    "IT": {"flatrate": [{"provider_id": 8, "provider_name": "Fixture"}]}
                }
            }
        assert path in ("/movie/3", "/movie/4")
        return {"runtime": 101 if path.endswith("3") else 100}

    monkeypatch.setattr(catalog, "request", fake)
    result = catalog.discover(
        "IT",
        [8],
        [12],
        100,
        exclude_ids={2},
        filters=MovieFilters(
            similar_to="Example",
            similar_year=1999,
            year_from=2000,
            original_language="en",
            min_rating=7,
        ),
    )
    assert [m["tmdb_id"] for m in result["movies"]] == [4]


def test_empty_filmography_does_not_fall_back_to_popularity(catalog, monkeypatch):
    def fake(path, params):
        if path == "/search/person":
            return {"results": [{"id": 11, "name": "Fixture"}]}
        assert path == "/person/11/movie_credits"
        return {"crew": []}

    monkeypatch.setattr(catalog, "request", fake)
    assert not catalog.discover("IT", [8], filters=MovieFilters(director="Fixture"))[
        "movies"
    ]


def test_confirm_offer_and_runtime(catalog, monkeypatch):
    item = dict(id=14, title="Fixture", similar=False)
    movie = catalog.verify(item, "IT", [8], 100)
    assert "included_on" not in movie

    def fake(path, params):
        assert path == "/movie/14" and params["append_to_response"] == "watch/providers"
        return {
            "runtime": 100,
            "watch/providers": {
                "results": {
                    "IT": {"flatrate": [{"provider_name": "A", "provider_id": 8}]}
                }
            },
        }

    monkeypatch.setattr(catalog, "request", fake)
    assert catalog.details(movie, "IT", [8], 100)["included_on"] == [
        dict(id=8, name="A")
    ]
    assert catalog.details(movie, "IT", [8], 99) is None
    assert catalog.details(movie, "IT", [9], 100) is None
