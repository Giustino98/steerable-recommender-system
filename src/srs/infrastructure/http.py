from functools import cache
from urllib.parse import urlencode

import httpx


@cache
def client() -> httpx.Client:
    return httpx.Client(
        timeout=12, limits=httpx.Limits(max_connections=8, max_keepalive_connections=8)
    )


def get_json(url: str, params: dict[str, object], headers: dict[str, str]) -> dict:
    try:
        response = client().get(f"{url}?{urlencode(params)}", headers=headers)
        response.raise_for_status()
        data = response.json()
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(
            f"Upstream returned HTTP {exc.response.status_code}."
        ) from None
    except httpx.RequestError:
        raise RuntimeError("Upstream request failed.") from None
    except ValueError:
        raise RuntimeError("Upstream returned invalid JSON.") from None
    if not isinstance(data, dict):
        raise RuntimeError("Expected a JSON object from upstream.")
    return data
