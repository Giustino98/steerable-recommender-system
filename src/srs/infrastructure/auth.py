import os
from urllib.parse import urlsplit

from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.github import GitHubProvider


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing {name}")
    return value


class OwnerAuth(GitHubProvider):
    def __init__(self, base_url: str, owner: int):
        super().__init__(
            client_id=required("GITHUB_CLIENT_ID"),
            client_secret=required("GITHUB_CLIENT_SECRET"),
            base_url=base_url,
            required_scopes=["read:user"],
            allowed_client_redirect_uris=[
                "https://chatgpt.com/connector_platform_oauth_redirect",
                "https://chatgpt.com/connector/oauth/*",
            ],
            jwt_signing_key=required("JWT_SIGNING_KEY"),
        )
        self.owner = owner

    async def verify_token(self, token: str) -> AccessToken | None:
        verified = await super().verify_token(token)
        if verified is None or str(verified.claims.get("sub")) != str(self.owner):
            return None
        return verified


def authentication() -> OwnerAuth | None:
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
        or parts.username
    ):
        raise RuntimeError("RENDER_EXTERNAL_URL must be an HTTPS origin")
    owner = int(required("GITHUB_OWNER_ID"))
    if owner <= 0 or len(required("JWT_SIGNING_KEY")) < 32:
        raise RuntimeError("Invalid owner ID or signing key")
    required("TMDB_READ_TOKEN")
    return OwnerAuth(url, owner)
