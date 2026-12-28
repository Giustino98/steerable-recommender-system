import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from srs.domain.intent import InvalidInput, country_code

BASE = "https://api.themoviedb.org/3"
ATTRIBUTION = "This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability data provided by JustWatch via TMDB."


def request(path: str, params: dict[str, object]) -> dict:
    token = os.environ.get("TMDB_READ_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "TMDB_READ_TOKEN is missing. Configure it locally to enable live catalog tests."
        )
    req = Request(
        f"{BASE}{path}?{urlencode(params)}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    try:
        with urlopen(req, timeout=12) as res:
            return json.load(res)
    except HTTPError as exc:
        raise RuntimeError(f"TMDB returned HTTP {exc.code}.") from None
    except (URLError, TimeoutError, ValueError):
        raise RuntimeError("TMDB unavailable or returned invalid JSON.") from None


def providers(country: str = "IT") -> dict:
    country = country_code(country)
    data = request(
        "/watch/providers/movie", {"watch_region": country, "language": "it-IT"}
    )
    return {
        "country": country,
        "source": "TMDB / JustWatch",
        "attribution": ATTRIBUTION,
        "providers": [
            {"id": p["provider_id"], "name": p["provider_name"]}
            for p in data["results"]
        ],
    }


def discover(
    country: str,
    provider_ids: list[int],
    genre_ids: list[int] | None = None,
    max_runtime: int | None = None,
    limit: int = 5,
    *,
    exclude_ids: set[int] | None = None,
) -> dict:
    country = country_code(country)
    if not 1 <= len(provider_ids) <= 10 or any(i <= 0 for i in provider_ids):
        raise InvalidInput(
            "Supply 1–10 positive provider IDs from list_streaming_providers."
        )
    if not 1 <= limit <= 5:
        raise InvalidInput("Limit must be 1–5 for the PoC.")
    if genre_ids and (len(genre_ids) > 10 or any(i <= 0 for i in genre_ids)):
        raise InvalidInput("Use at most 10 positive TMDB genre IDs.")
    if max_runtime is not None and not 1 <= max_runtime <= 600:
        raise InvalidInput("Runtime must be 1–600 minutes.")
    params: dict[str, object] = {
        "watch_region": country,
        "with_watch_providers": "|".join(map(str, provider_ids)),
        "with_watch_monetization_types": "flatrate",
        "include_adult": "false",
        "language": "it-IT",
        "sort_by": "popularity.desc",
        "page": 1,
    }
    if genre_ids:
        params["with_genres"] = "|".join(map(str, genre_ids))
    if max_runtime is not None:
        params["with_runtime.lte"] = max_runtime
    results = request("/discover/movie", params)["results"]
    movies: list[dict] = []
    for item in results:
        if exclude_ids and item["id"] in exclude_ids:
            continue
        if len(movies) >= limit:
            break
        movie_id = item["id"]
        availability = request(f"/movie/{movie_id}/watch/providers", {})["results"].get(
            country, {}
        )
        included = [
            {"id": p["provider_id"], "name": p["provider_name"]}
            for p in availability.get("flatrate", [])
            if p["provider_id"] in provider_ids
        ]
        if not included:
            continue
        movies.append(
            {
                "tmdb_id": movie_id,
                "title": item["title"],
                "release_date": item.get("release_date"),
                "overview": item.get("overview"),
                "included_on": included,
                "availability_link": availability.get("link"),
            }
        )
    return {
        "country": country,
        "source": "TMDB / JustWatch",
        "attribution": ATTRIBUTION,
        "movies": movies,
        "note": "Live API lookup, not a playback guarantee. Popularity order is only a baseline; availability may lag or depend on subscription tier.",
    }
