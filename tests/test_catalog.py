import pytest

from srs.infrastructure import tmdb as catalog


def test_no_token(monkeypatch):
    monkeypatch.delenv("TMDB_READ_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="TMDB_READ_TOKEN"):
        catalog.providers()


def test_providers(monkeypatch):
    def fake(path, params):
        assert path == "/watch/providers/movie"
        assert params["watch_region"] == "IT"
        return {"results": [{"provider_id": 8, "provider_name": "Test provider"}]}

    monkeypatch.setattr(catalog, "request", fake)
    assert catalog.providers()["providers"] == [{"id": 8, "name": "Test provider"}]


def test_discover_filters_and_verifies(monkeypatch):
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


def test_empty_providers():
    with pytest.raises(ValueError):
        catalog.discover("IT", [])
