import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from fastmcp import FastMCP
from fastmcp.server.auth.providers.google import GoogleProvider, GoogleTokenVerifier

from srs.infrastructure.auth import authentication


@pytest.fixture
def remote(monkeypatch):
    monkeypatch.delenv("LEGACY_OWNER_GOOGLE_SUB", raising=False)
    monkeypatch.setenv("SRS_MODE", "remote")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://movies.example.org")
    monkeypatch.setenv("GOOGLE_ALLOWED_EMAILS", "owner@gmail.com, guest@example.org")
    monkeypatch.setenv("LEGACY_OWNER_GMAIL", "owner@gmail.com")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test")
    monkeypatch.setenv("JWT_SIGNING_KEY", "a" * 48)
    monkeypatch.setenv("TMDB_READ_TOKEN", "test")


def test_render_cannot_disable_auth(remote, monkeypatch):
    monkeypatch.setenv("SRS_MODE", "local")
    with pytest.raises(RuntimeError):
        authentication()


def test_missing_secret_fails_closed(remote, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET")
    with pytest.raises(RuntimeError, match="GOOGLE_CLIENT_SECRET"):
        authentication()


def test_claude_oauth_redirect_is_allowed(remote, monkeypatch):
    allowed_uris = {}
    original_init = GoogleProvider.__init__

    def capture_allowed_uris(self, *args, **kwargs):
        allowed_uris.update(kwargs)
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(GoogleProvider, "__init__", capture_allowed_uris)
    authentication()

    assert (
        "https://claude.ai/api/mcp/auth_callback"
        in allowed_uris["allowed_client_redirect_uris"]
    )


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


@pytest.mark.parametrize(
    "changes,allowed",
    [
        ({}, True),
        ({"email": "Guest@example.org", "email_verified": "true"}, True),
        ({"email": "outsider@example.org"}, False),
        ({"email_verified": False}, False),
        ({"email_verified": "false"}, False),
        ({"sub": ""}, False),
        ({"aud": "another-client"}, False),
    ],
)
def test_google_access(remote, monkeypatch, changes, allowed):
    auth = authentication()

    async def exercise():
        async def google(request):
            if request.url.path == "/tokeninfo":
                return httpx.Response(
                    200,
                    json={
                        "aud": "test",
                        "sub": "123",
                        "email": "owner@gmail.com",
                        "email_verified": True,
                        "scope": "openid https://www.googleapis.com/auth/userinfo.email",
                        "expires_in": 3600,
                        **changes,
                    },
                )
            return httpx.Response(200, json={})

        async with httpx.AsyncClient(transport=httpx.MockTransport(google)) as upstream:
            verified = await GoogleTokenVerifier(
                required_scopes=["openid", "email"], http_client=upstream
            ).verify_token("test")
        monkeypatch.setattr(
            GoogleProvider, "verify_token", AsyncMock(return_value=verified)
        )
        assert (await auth.verify_token("test") is not None) == allowed
        if allowed:
            identity = auth.identity(verified)
            assert identity.subject == "google:123"
            assert identity.claim_legacy == (not changes)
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

    asyncio.run(exercise())


def test_no_local_fallback_when_credentials_are_missing(remote):
    with pytest.raises(PermissionError):
        authentication().viewer()


def test_no_automatic_access_or_untrusted_legacy_owner(remote, monkeypatch):
    monkeypatch.delenv("GOOGLE_ALLOWED_EMAILS")
    with pytest.raises(RuntimeError, match="GOOGLE_ALLOWED_EMAILS"):
        authentication()
    monkeypatch.setenv("GOOGLE_ALLOWED_EMAILS", "guest@example.org")
    monkeypatch.setenv("LEGACY_OWNER_GMAIL", "guest@example.org")
    with pytest.raises(RuntimeError, match="LEGACY_OWNER_GMAIL"):
        authentication()


def test_explicit_owner_subject_is_independent_of_email(remote, monkeypatch):
    from fastmcp.server.auth import AccessToken

    monkeypatch.setenv("LEGACY_OWNER_GOOGLE_SUB", "123")
    with pytest.raises(RuntimeError, match="only one"):
        authentication()
    monkeypatch.delenv("LEGACY_OWNER_GMAIL")
    auth = authentication()
    for subject in ("123", "456"):
        claims = {
            "aud": "test",
            "email": "guest@example.org",
            "sub": subject,
            "email_verified": True,
        }
        identity = auth.identity(
            AccessToken(token="test", client_id=subject, scopes=[], claims=claims)
        )
        assert identity.claim_legacy == (subject == "123")
