import httpx
import pytest

from srs.infrastructure import http
from srs.infrastructure.postgres import Postgres


def test_empty_database_url_fails_before_connecting():
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        Postgres("  ")


@pytest.mark.parametrize(
    "status,body,reason",
    [
        (429, "private response", "HTTP 429"),
        (503, "private response", "HTTP 503"),
        (200, "private response", "invalid JSON"),
        (200, "[]", "JSON object"),
    ],
)
def test_http_errors_fail_without_leaking_inputs(monkeypatch, status, body, reason):
    def respond(request):
        assert request.url.params["query"] == "private search"
        assert request.headers["Authorization"] == "Bearer private"
        return httpx.Response(status, text=body)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(http, "client", lambda: client)
        with pytest.raises(RuntimeError, match=reason) as error:
            http.get_json(
                "https://example.org/catalog",
                {"query": "private search"},
                {"Authorization": "Bearer private"},
            )
        assert "private" not in str(error.value)
