import re
from collections.abc import Iterator
from itertools import islice

from srs.domain.constraints import country_code, validate_constraints
from srs.domain.errors import InvalidInput, Problem
from srs.domain.value_objects import MovieFilters
from srs.infrastructure.http import HttpClient
from srs.infrastructure.observability import inputs, outputs, span

BASE = "https://api.themoviedb.org/3"


def candidate(item: dict) -> dict:
    return {
        "tmdb_id": item["id"],
        "title": item["title"],
        "release_date": item.get("release_date"),
        "overview": item.get("overview"),
        "rating": item.get("vote_average"),
        "votes": item.get("vote_count"),
        "original_language": item.get("original_language"),
        "genre_ids": item.get("genre_ids", []),
        "poster_path": item.get("poster_path"),
    }


def discover_params(
    country: str,
    provider_ids: list[int],
    genre_ids: list[int] | None,
    max_runtime: int | None,
    filters: MovieFilters,
) -> dict[str, object]:
    params: dict[str, object] = {
        "watch_region": country,
        "with_watch_providers": "|".join(map(str, provider_ids)),
        "with_watch_monetization_types": "flatrate",
        "include_adult": "false",
        "language": "it-IT",
        "sort_by": "popularity.desc",
    }
    if genre_ids:
        params["with_genres"] = "|".join(map(str, genre_ids))
    if max_runtime is not None:
        params["with_runtime.lte"] = max_runtime
    if filters.year_from:
        params["primary_release_date.gte"] = f"{filters.year_from}-01-01"
    if filters.year_to:
        params["primary_release_date.lte"] = f"{filters.year_to}-12-31"
    if filters.min_rating is not None:
        params["vote_average.gte"] = filters.min_rating
    if filters.min_votes is not None:
        params["vote_count.gte"] = filters.min_votes
    if filters.original_language:
        params["with_original_language"] = filters.original_language
    return params


def subscriptions(availability: dict, provider_ids: list[int]) -> list[dict]:
    return [
        {"id": p["provider_id"], "name": p["provider_name"]}
        for p in availability.get("flatrate", [])
        if p["provider_id"] in provider_ids
    ]


class TmdbCatalog:
    ATTRIBUTION = "This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability data provided by JustWatch via TMDB."

    def __init__(self, http: HttpClient, token: str):
        self._http = http
        self._token = token.strip()

    def request(self, path: str, params: dict[str, object]) -> dict:
        route = re.sub(r"/[0-9]+(?=/|$)", "/{id}", path)
        with span("tmdb.get " + route, "tool") as current:
            inputs(current, method="GET", route=route, page=params.get("page"))
            data = self.fetch(path, params)
            results = data.get("results")
            outputs(
                current,
                status="ok",
                count=len(results) if isinstance(results, list) else None,
            )
            return data

    def fetch(self, path: str, params: dict[str, object]) -> dict:
        token = self._token
        if not token:
            raise RuntimeError(
                "TMDB_READ_TOKEN is missing. Configure it locally to enable live catalog tests."
            )
        return self._http.get_json(
            f"{BASE}{path}",
            params,
            {"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )

    def providers(self, country: str = "IT") -> dict:
        country = country_code(country)
        data = self.request(
            "/watch/providers/movie", {"watch_region": country, "language": "it-IT"}
        )
        return {
            "country": country,
            "source": "TMDB / JustWatch",
            "attribution": self.ATTRIBUTION,
            "providers": [
                {"id": p["provider_id"], "name": p["provider_name"]}
                for p in data["results"]
            ],
        }

    def resolve(self, kind: str, name: str, year: int | None = None) -> int:
        params: dict[str, object] = {"query": name, "include_adult": "false"}
        if kind == "movie":
            params["language"] = "it-IT"
            if year:
                params["primary_release_year"] = year
        data = self.request(f"/search/{kind}", params)
        matches = {
            row["id"]
            for row in data["results"]
            if any(
                (row.get(key) or "").casefold() == name.casefold()
                for key in ("name", "original_name", "title", "original_title")
            )
            and (not year or (row.get("release_date") or "")[:4] == str(year))
        }
        if not matches:
            raise Problem(
                f"{kind}_not_found",
                "Use an exact English keyword."
                if kind == "keyword"
                else f"Check the exact {kind} name or title.",
            )
        if len(matches) > 1:
            raise Problem(
                f"ambiguous_{kind}",
                "Specify similar_year."
                if kind == "movie"
                else f"Ask for a more specific {kind} name.",
            )
        return matches.pop()

    def filmography(self, person_id: int, role: str) -> set[int]:
        credits = self.request(f"/person/{person_id}/movie_credits", {})
        if role == "director":
            return {
                movie["id"] for movie in credits["crew"] if movie["job"] == "Director"
            }
        return {movie["id"] for movie in credits["cast"]}

    def pages(self, path: str, params: dict[str, object]) -> Iterator[dict]:
        for page in range(1, 4):
            data = self.request(path, {**params, "page": page})
            yield from data["results"]
            if page >= data.get("total_pages", 1):
                break

    def similar_movies(
        self, filters: MovieFilters, title: str, genres: list[int], excluded: set[int]
    ) -> Iterator[dict]:
        seed = self.resolve("movie", title, filters.similar_year)
        for item in self.pages(f"/movie/{seed}/similar", {"language": "it-IT"}):
            movie_id = item["id"]
            if movie_id == seed or movie_id in excluded or item.get("adult"):
                continue
            if genres and not set(genres).intersection(item["genre_ids"]):
                continue
            if (
                filters.original_language
                and item["original_language"] != filters.original_language
            ):
                continue
            year = (item.get("release_date") or "")[:4]
            if (filters.year_from or filters.year_to) and (
                not year.isdigit()
                or not (filters.year_from or 1870)
                <= int(year)
                <= (filters.year_to or 2100)
            ):
                continue
            if item["vote_average"] < (filters.min_rating or 0) or item[
                "vote_count"
            ] < (filters.min_votes or 0):
                continue
            yield item

    def candidates_for_query(
        self,
        filters: MovieFilters,
        params: dict[str, object],
        genre_ids: list[int],
        excluded: set[int],
    ) -> Iterator[dict]:
        credits: list[set[int]] = []
        for role, name, key in (
            ("director", filters.director, "with_crew"),
            ("actor", filters.actor, "with_cast"),
        ):
            if name:
                person_id = self.resolve("person", name)
                params[key] = person_id
                credits.append(self.filmography(person_id, role))

        seen = set(excluded)
        results = (
            self.similar_movies(filters, filters.similar_to, genre_ids, seen)
            if filters.similar_to
            else self.pages("/discover/movie", params)
        )
        if any(not ids for ids in credits):
            return
        for item in results:
            movie_id = item["id"]
            if movie_id in seen or any(movie_id not in ids for ids in credits):
                continue
            seen.add(movie_id)
            yield item

    def available_movie(
        self,
        item: dict,
        country: str,
        provider_ids: list[int],
        max_runtime: int | None,
        keyword_id: int | None,
    ) -> dict | None:
        movie_id = item["id"]
        availability = self.request(f"/movie/{movie_id}/watch/providers", {})[
            "results"
        ].get(country, {})
        included = subscriptions(availability, provider_ids)
        if not included:
            return None
        extra = {}
        if max_runtime or keyword_id:
            details = self.request(
                f"/movie/{movie_id}", {"append_to_response": "keywords"}
            )
            extra["runtime"] = details["runtime"]
            if max_runtime and not 0 < (details["runtime"] or 0) <= max_runtime:
                return None
            if keyword_id and keyword_id not in {
                k["id"] for k in details["keywords"]["keywords"]
            }:
                return None
        return dict(
            candidate(item),
            **extra,
            included_on=included,
            availability_link=availability.get("link"),
        )

    def discover(
        self,
        country: str,
        provider_ids: list[int],
        genre_ids: list[int] | None = None,
        max_runtime: int | None = None,
        limit: int = 5,
        *,
        exclude_ids: set[int] | None = None,
        filters: MovieFilters | None = None,
    ) -> dict:
        filters = filters or MovieFilters()
        filters.validate_query()
        country = country_code(country)
        validate_constraints(provider_ids, genre_ids, max_runtime)
        if not 1 <= limit <= 5:
            raise InvalidInput("Use a limit between 1 and 5.")
        params = discover_params(country, provider_ids, genre_ids, max_runtime, filters)
        keyword_id = (
            self.resolve("keyword", filters.keyword) if filters.keyword else None
        )
        if keyword_id:
            params["with_keywords"] = keyword_id
        candidates = self.candidates_for_query(
            filters, params, genre_ids or [], exclude_ids or set()
        )
        movies: list[dict] = []
        for item in islice(candidates, 20):
            movie = self.available_movie(
                item,
                country,
                provider_ids,
                max_runtime if filters.similar_to else None,
                keyword_id if filters.similar_to else None,
            )
            if movie:
                movies.append(movie)
            if len(movies) >= limit:
                break
        return {
            "country": country,
            "source": "TMDB / JustWatch",
            "attribution": self.ATTRIBUTION,
            "filters": filters.model_dump(exclude_none=True),
            "movies": movies,
            "note": "Live API lookup, not a playback guarantee. Checked up to three pages and 20 provider lookups. Results are not exhaustive.",
        }

    def sample(
        self,
        country: str,
        provider_ids: list[int],
        genre_ids: list[int],
        max_runtime: int | None,
        filters: MovieFilters,
        excluded: set[int],
    ) -> list[dict]:
        params = discover_params(country, provider_ids, genre_ids, max_runtime, filters)
        keyword_id = (
            self.resolve("keyword", filters.keyword) if filters.keyword else None
        )
        if keyword_id:
            params["with_keywords"] = keyword_id
        candidates = self.candidates_for_query(filters, params, genre_ids, excluded)
        return [
            dict(
                item,
                similar=bool(filters.similar_to),
                required_keyword=keyword_id if filters.similar_to else None,
            )
            for item in islice(candidates, 50)
        ]

    def verify(
        self, item: dict, country: str, provider_ids: list[int], max_runtime: int | None
    ) -> dict | None:
        if not item["similar"]:
            return candidate(item)
        return self.details(
            candidate(item),
            country,
            provider_ids,
            max_runtime,
            item["required_keyword"],
        )

    def details(
        self,
        movie: dict,
        country: str,
        provider_ids: list[int],
        max_runtime: int | None,
        keyword: int | None = None,
    ) -> dict | None:
        if "included_on" in movie:
            return movie
        append = "watch/providers,keywords" if keyword else "watch/providers"
        data = self.request(
            f"/movie/{movie['tmdb_id']}", {"append_to_response": append}
        )
        availability = data["watch/providers"]["results"].get(country, {})
        included = subscriptions(availability, provider_ids)
        if not included:
            return None
        if max_runtime and not 0 < (data["runtime"] or 0) <= max_runtime:
            return None
        if keyword and keyword not in {k["id"] for k in data["keywords"]["keywords"]}:
            return None
        return dict(
            movie,
            runtime=data["runtime"],
            included_on=included,
            availability_link=availability.get("link"),
        )

    def identify(self, title: str, year: int) -> dict:
        key = self.resolve("movie", title, year)
        data = self.request(f"/movie/{key}", {"language": "it-IT"})
        return dict(
            tmdb_id=key,
            title=data["title"],
            genre_ids=[g["id"] for g in data["genres"]],
        )
