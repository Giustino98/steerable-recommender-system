from threading import Lock
from time import monotonic, sleep
from urllib.parse import urlencode

import httpx


class HttpClient:
    def __init__(self, client: httpx.Client, *, per_second: int):
        self._client = client
        self._interval = 1 / per_second
        self._lock = Lock()
        self._next_request = 0.0

    def _wait(self) -> None:
        with self._lock:
            delay = self._next_request - monotonic()
            if delay > 0:
                sleep(delay)
            self._next_request = monotonic() + self._interval

    def _get(self, url: str, headers: dict[str, str]) -> httpx.Response:
        self._wait()
        response = self._client.get(url, headers=headers)
        if response.status_code == 429:
            retry = response.headers.get("Retry-After", "1")
            if retry.isdecimal() and len(retry) <= 2 and int(retry) <= 3:
                with self._lock:
                    self._next_request = max(
                        self._next_request, monotonic() + int(retry)
                    )
                self._wait()
                response = self._client.get(url, headers=headers)
        return response

    def get_json(
        self, url: str, params: dict[str, object], headers: dict[str, str]
    ) -> dict:
        try:
            response = self._get(f"{url}?{urlencode(params)}", headers)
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
