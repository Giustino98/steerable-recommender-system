import re

from srs.domain.errors import InvalidInput


def country_code(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z]{2}", value):
        raise InvalidInput("Use a two-letter ISO country code, e.g. IT.")
    return value.upper()


def validate_constraints(
    provider_ids: list[int], genre_ids: list[int] | None, max_runtime: int | None
) -> None:
    if not 1 <= len(provider_ids) <= 10 or any(i <= 0 for i in provider_ids):
        raise InvalidInput(
            "Supply 1–10 positive provider IDs from list_streaming_providers."
        )
    if genre_ids and (len(genre_ids) > 10 or any(i <= 0 for i in genre_ids)):
        raise InvalidInput("Use at most 10 positive TMDB genre IDs.")
    if max_runtime is not None and not 1 <= max_runtime <= 600:
        raise InvalidInput("Runtime must be 1–600 minutes.")
