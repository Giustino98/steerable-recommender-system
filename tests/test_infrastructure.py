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


def test_throttling_retries_once_only():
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


def test_composition_root_releases_resources_on_error(monkeypatch):
    from contextlib import contextmanager

    from srs import server

    active = []
    clients = []
    executors = []
    client_factory = httpx.Client
    executor_factory = server.ThreadPoolExecutor

    @contextmanager
    def resource(name, **kwargs):
        active.append(name)
        try:
            yield object()
        finally:
            active.remove(name)

    def open_http(**kwargs):
        clients.append(client_factory(**kwargs))
        return clients[-1]

    def workers(**kwargs):
        executors.append(executor_factory(**kwargs))
        return executors[-1]

    monkeypatch.setattr(server, "authentication", lambda: None)
    monkeypatch.setattr(server, "tracing", lambda: resource("tracing"))
    monkeypatch.setattr(server, "postgres", resource)
    monkeypatch.setenv("DATABASE_URL", "db")
    monkeypatch.setattr(server.httpx, "Client", open_http)
    monkeypatch.setattr(server, "ThreadPoolExecutor", workers)
    with pytest.raises(RuntimeError, match="fixture shutdown"):
        with server.build_server():
            assert active == ["tracing", "db"]
            assert not clients[0].is_closed
            assert executors[0].submit(lambda: 42).result() == 42
            raise RuntimeError("fixture shutdown")
    assert active == []
    assert clients[0].is_closed
    with pytest.raises(RuntimeError):
        executors[0].submit(lambda: 42)


def test_shared_rate_limit(monkeypatch):
    clock = [0.0]
    starts = []

    def advance(delay):
        clock[0] += delay

    def respond(request):
        starts.append(clock[0])
        return httpx.Response(200, json={})

    monkeypatch.setattr(http, "monotonic", lambda: clock[0])
    monkeypatch.setattr(http, "sleep", advance)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        transport = http.HttpClient(client, per_second=20)
        for _ in range(21):
            transport.get_json("https://example.org", {}, {})
    assert starts == pytest.approx([i / 20 for i in range(21)])
