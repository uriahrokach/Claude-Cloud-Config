"""OAuth 2.0 device authorization grant (RFC 8628) and token refresh.

The device flow works in any terminal, over SSH and in WSL, with no local browser
or callback port needed."""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from ccfg.tokens import TokenSet

_DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


class LoginError(Exception):
    pass


class RefreshError(Exception):
    """The refresh token was rejected; the user has to log in again."""


@dataclass(frozen=True, slots=True)
class ServerAuthConfig:
    issuer: str
    client_id: str
    audience: str

    @classmethod
    def fetch(cls, client: httpx.Client, server_url: str) -> ServerAuthConfig:
        response = client.get(f"{server_url}/v1/client-config")
        response.raise_for_status()
        body = response.json()
        return cls(
            issuer=body["oidcIssuer"],
            client_id=body["oidcClientId"],
            audience=body["oidcAudience"],
        )


@dataclass(frozen=True, slots=True)
class DeviceCode:
    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str | None
    interval: int
    expires_in: int


def start_device_flow(client: httpx.Client, auth: ServerAuthConfig) -> tuple[DeviceCode, str]:
    discovery = client.get(f"{auth.issuer}/.well-known/openid-configuration")
    discovery.raise_for_status()
    endpoints = discovery.json()
    response = client.post(
        endpoints["device_authorization_endpoint"],
        data={"client_id": auth.client_id, "scope": "openid profile email offline_access"},
    )
    if response.is_error:
        raise LoginError(f"device authorization failed: {response.text}")
    body = response.json()
    code = DeviceCode(
        device_code=body["device_code"],
        user_code=body["user_code"],
        verification_uri=body["verification_uri"],
        verification_uri_complete=body.get("verification_uri_complete"),
        interval=int(body.get("interval", 5)),
        expires_in=int(body.get("expires_in", 600)),
    )
    return code, endpoints["token_endpoint"]


def poll_device_flow(
    client: httpx.Client,
    *,
    code: DeviceCode,
    token_endpoint: str,
    client_id: str,
    sleep: Callable[[float], None] = time.sleep,
) -> TokenSet:
    interval = code.interval
    deadline = time.monotonic() + code.expires_in
    while time.monotonic() < deadline:
        sleep(interval)
        response = client.post(
            token_endpoint,
            data={
                "grant_type": _DEVICE_GRANT,
                "device_code": code.device_code,
                "client_id": client_id,
            },
        )
        if response.is_success:
            return _token_set(response.json(), token_endpoint=token_endpoint, client_id=client_id)
        error = response.json().get("error")
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            interval += 5
            continue
        raise LoginError(f"login failed: {error or response.text}")
    raise LoginError("login timed out; run `ccfg login` again")


def refresh(client: httpx.Client, tokens: TokenSet) -> TokenSet:
    if not tokens.refresh_token:
        raise RefreshError("no refresh token")
    response = client.post(
        tokens.token_endpoint,
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens.refresh_token,
            "client_id": tokens.client_id,
        },
    )
    if response.status_code in (400, 401):
        raise RefreshError(response.text)
    response.raise_for_status()
    return _token_set(
        response.json(),
        token_endpoint=tokens.token_endpoint,
        client_id=tokens.client_id,
        previous=tokens,
    )


def _token_set(
    body: dict, *, token_endpoint: str, client_id: str, previous: TokenSet | None = None
) -> TokenSet:
    return TokenSet(
        access_token=body["access_token"],
        # Some IdPs rotate refresh tokens, others keep the old one valid.
        refresh_token=body.get("refresh_token") or (previous.refresh_token if previous else None),
        expires_at=time.time() + int(body.get("expires_in", 300)),
        token_endpoint=token_endpoint,
        client_id=client_id,
        username=_username(body["access_token"]) or (previous.username if previous else "unknown"),
    )


def _username(access_token: str) -> str | None:
    """Best-effort display name from the JWT payload (display only; the server verifies)."""
    try:
        payload = access_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return None
    return claims.get("preferred_username") or claims.get("email") or claims.get("sub")
