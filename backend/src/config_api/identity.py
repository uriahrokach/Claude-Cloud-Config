"""Who is calling. The rest of the service depends only on the ``IdentityProvider`` protocol,
so the authentication backend is swapped by configuration, not code changes."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import jwt


class AuthenticationError(Exception):
    """The presented credentials are missing, invalid or expired."""


@dataclass(frozen=True, slots=True)
class Principal:
    username: str
    groups: frozenset[str]


class IdentityProvider(Protocol):
    def authenticate(self, token: str) -> Principal: ...


class OidcIdentityProvider:
    """Verifies RS/ES-signed JWT access tokens against the issuer's published keys."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        jwks_url: str | None = None,
        groups_claim: str = "groups",
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._groups_claim = groups_claim
        self._jwks = jwt.PyJWKClient(jwks_url or f"{issuer}/protocol/openid-connect/certs")

    def authenticate(self, token: str) -> Principal:
        try:
            signing_key = self._jwks.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256", "RS384", "RS512", "ES256", "ES384"],
                audience=self._audience,
                issuer=self._issuer,
                options={"require": ["exp", "iat", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise AuthenticationError(str(exc)) from exc

        groups = claims.get(self._groups_claim) or []
        return Principal(
            username=claims.get("preferred_username") or claims.get("email") or claims["sub"],
            # Keycloak may emit full paths ("/team"); policies use plain names.
            groups=frozenset(group.strip("/") for group in groups),
        )


class StaticIdentityProvider:
    """Development only: fixed bearer tokens mapped to users, loaded from a JSON file.

    File format: {"<token>": {"username": "alice", "groups": ["claude-admins"]}}
    """

    def __init__(self, path: Path) -> None:
        users = json.loads(path.read_text(encoding="utf-8"))
        self._users = {
            token: Principal(username=user["username"], groups=frozenset(user.get("groups", [])))
            for token, user in users.items()
        }

    def authenticate(self, token: str) -> Principal:
        try:
            return self._users[token]
        except KeyError:
            raise AuthenticationError("unknown token") from None
