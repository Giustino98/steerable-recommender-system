import os
from urllib.parse import urlsplit

from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.google import GoogleProvider
from fastmcp.server.dependencies import get_access_token
from pydantic import BaseModel, ConfigDict


class Viewer(BaseModel):
    model_config = ConfigDict(frozen=True)
    subject: str
    claim_legacy: bool = False


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing {name}")
    return value


class GoogleAuth(GoogleProvider):
    def __init__(self, base_url: str):
        self.audience = required("GOOGLE_CLIENT_ID")
        self.invites = {
            email.strip().lower()
            for email in required("GOOGLE_ALLOWED_EMAILS").split(",")
        }
        if any(
            email.count("@") != 1 or not all(email.split("@")) for email in self.invites
        ):
            raise RuntimeError(
                "Provide a comma-separated list of invited Google addresses"
            )
        self.owner = os.getenv("LEGACY_OWNER_GMAIL", "").strip().lower()
        self.owner_sub = os.getenv("LEGACY_OWNER_GOOGLE_SUB", "").strip()
        if self.owner_sub and self.owner:
            raise RuntimeError("Configure only one legacy owner identifier")
        if self.owner and (
            self.owner not in self.invites or not self.owner.endswith("@gmail.com")
        ):
            raise RuntimeError("LEGACY_OWNER_GMAIL must be an invited Gmail address")
        key = required("JWT_SIGNING_KEY")
        if len(key) < 32:
            raise RuntimeError("Invalid signing key")
        super().__init__(
            client_id=self.audience,
            client_secret=required("GOOGLE_CLIENT_SECRET"),
            base_url=base_url,
            required_scopes=[
                "openid",
                "https://www.googleapis.com/auth/userinfo.email",
            ],
            allowed_client_redirect_uris=[
                "https://chatgpt.com/connector_platform_oauth_redirect",
                "https://chatgpt.com/connector/oauth/*",
                "https://claude.ai/api/mcp/auth_callback",
            ],
            forward_resource=False,
            jwt_signing_key=key,
        )

    def identity(self, token: AccessToken | None) -> Viewer | None:
        if not token:
            return None
        claims = token.claims
        sub = claims.get("sub")
        email = claims.get("email")
        if (
            claims.get("aud") != self.audience
            or not isinstance(sub, str)
            or not sub.strip()
            or not isinstance(email, str)
            or email.lower() not in self.invites
            or not (
                claims.get("email_verified") is True
                or claims.get("email_verified") == "true"
            )
        ):
            return None
        return Viewer(
            subject="google:" + sub,
            claim_legacy=sub == self.owner_sub or email.lower() == self.owner,
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        verified = await super().verify_token(token)
        return verified if self.identity(verified) else None

    def viewer(self) -> Viewer:
        viewer = self.identity(get_access_token())
        if not viewer:
            raise PermissionError("Verified Google identity required")
        return viewer


def authentication() -> GoogleAuth | None:
    mode = os.getenv("SRS_MODE", "remote")
    if (
        mode == "local"
        and not os.getenv("RENDER")
        and not os.getenv("RENDER_EXTERNAL_URL")
    ):
        return None
    if mode != "remote":
        raise RuntimeError("Only remote mode is allowed on Render")
    url = required("RENDER_EXTERNAL_URL").rstrip("/")
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.path
        or parts.query
        or parts.fragment
        or parts.username is not None
    ):
        raise RuntimeError("RENDER_EXTERNAL_URL must be an HTTPS origin")
    required("TMDB_READ_TOKEN")
    return GoogleAuth(url)
