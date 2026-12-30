import httpx
import pytest

from srs.infrastructure import http
from srs.infrastructure.postgres import postgres


def test_empty_database_url_fails_before_connecting():
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        with postgres("  ", local=True):
            pytest.fail("Empty URL accepted")


@pytest.mark.parametrize(
    "status,body,reason",
    [
        (429, "private response", "HTTP 429"),
        (503, "private response", "HTTP 503"),
        (200, "private response", "invalid JSON"),
        (200, "[]", "JSON object"),
    ],
)
def test_http_errors_fail_without_leaking_inputs(status, body, reason):
    def respond(request):
        assert request.url.params["query"] == "private search"
        assert request.headers["Authorization"] == "Bearer private"
        return httpx.Response(status, text=body, headers={"Retry-After": "9"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        transport = http.HttpClient(client, per_second=20)
        with pytest.raises(RuntimeError, match=reason) as error:
            transport.get_json(
                "https://example.org/catalog",
                {"query": "private search"},
                {"Authorization": "Bearer private"},
            )
        assert "private" not in str(error.value)


def test_throttling_retries_once_only(monkeypatch):
    attempts = []

    def respond(request):
        attempts.append(request)
        return httpx.Response(429, headers={"Retry-After": "0"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(RuntimeError, match="429"):
            http.HttpClient(client, per_second=20).get_json(
                "https://example.org", {}, {}
            )
    assert len(attempts) == 2
