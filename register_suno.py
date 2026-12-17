"""One-time public PKCE client registration for a Forge installation."""

import os
from urllib.parse import urlsplit

import httpx

from suno import OAUTH, SCOPES

if __name__ == "__main__":
    origin = os.environ["SUNO_ORIGIN"].rstrip("/")
    parsed = urlsplit(origin)
    if not (
        (
            parsed.scheme == "https"
            or (parsed.scheme == "http" and parsed.hostname == "localhost")
        )
        and parsed.hostname
        and not parsed.username
        and not parsed.password
        and not parsed.path
        and not parsed.query
        and not parsed.fragment
    ):
        raise SystemExit(
            "Set SUNO_ORIGIN to the exact public HTTPS origin or http://localhost:PORT"
        )
    response = httpx.post(
        OAUTH + "register/",
        timeout=30,
        json=dict(
            client_name="Voxa Forge",
            redirect_uris=[origin + "/api/suno/callback"],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method="none",
            scope=SCOPES,
        ),
    )
    response.raise_for_status()
    print("SUNO_CLIENT_ID=" + response.json()["client_id"])
