import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from fastmcp import FastMCP
from fastmcp.server.auth.providers.github import GitHubProvider, GitHubTokenVerifier

from srs.infrastructure.auth import authentication


@pytest.fixture
def remote(monkeypatch):
    monkeypatch.setenv("SRS_MODE", "remote")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://movies.example.org")
    monkeypatch.setenv("GITHUB_OWNER_ID", "42")
    monkeypatch.setenv("GITHUB_CLIENT_ID", "test")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "test")
    monkeypatch.setenv("JWT_SIGNING_KEY", "a" * 48)
    monkeypatch.setenv("TMDB_READ_TOKEN", "test")


def test_render_cannot_disable_auth(remote, monkeypatch):
    monkeypatch.setenv("SRS_MODE", "local")
    with pytest.raises(RuntimeError):
        authentication()


def test_missing_secret_fails_closed(remote, monkeypatch):
    monkeypatch.delenv("GITHUB_CLIENT_SECRET")
    with pytest.raises(RuntimeError, match="GITHUB_CLIENT_SECRET"):
        authentication()


def test_http_requires_auth(remote):
    app = FastMCP("test", auth=authentication()).http_app(path="/mcp")

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://movies.example.org",
        ) as client:
            response = await client.post("/mcp", json={})
            assert response.status_code == 401
            assert "resource_metadata" in response.headers["www-authenticate"]
            metadata = await client.get("/.well-known/oauth-authorization-server")
            assert metadata.status_code == 200
            assert "S256" in metadata.json()["code_challenge_methods_supported"]

    asyncio.run(exercise())


@pytest.mark.parametrize("user_id,allowed", [(42, True), (43, False)])
def test_github_owner(remote, monkeypatch, user_id, allowed):
    auth = authentication()

    async def exercise():
        response = httpx.Response(
            200,
            json={"login": "fixture", "id": user_id, "name": "Fixture", "email": None},
            headers={"X-OAuth-Scopes": "read:user"},
            request=httpx.Request("GET", "https://api.github.com/user"),
        )
        monkeypatch.setattr(httpx.AsyncClient, "get", AsyncMock(return_value=response))
        verified = await GitHubTokenVerifier(
            required_scopes=["read:user"]
        ).verify_token("test")
        assert verified is not None
        monkeypatch.setattr(
            GitHubProvider, "verify_token", AsyncMock(return_value=verified)
        )
        assert (await auth.verify_token("test") is not None) == allowed
        app = FastMCP("test", auth=auth).http_app(
            path="/mcp", stateless_http=True, json_response=True
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="https://movies.example.org",
            ) as client,
        ):
            response = await client.post(
                "/mcp",
                headers={
                    "Authorization": "Bearer test",
                    "Accept": "application/json, text/event-stream",
                },
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            )
            assert response.status_code == (200 if allowed else 401)
            if allowed:
                assert "tools" in response.json()["result"]

    asyncio.run(exercise())
