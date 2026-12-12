"""Persisted login state. Uses the OS credential store (Windows Credential Manager,
Secret Service on Linux) and falls back to a user-only file where none is available,
e.g. headless WSL or servers."""

from __future__ import annotations

import contextlib
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

import keyring
import keyring.errors

_SERVICE = "ccfg"
_ACCOUNT = "tokens"
_EXPIRY_SKEW_SECONDS = 30


@dataclass(frozen=True, slots=True)
class TokenSet:
    access_token: str
    refresh_token: str | None
    expires_at: float
    token_endpoint: str
    client_id: str
    username: str

    def access_token_valid(self, now: float | None = None) -> bool:
        return (now or time.time()) < self.expires_at - _EXPIRY_SKEW_SECONDS

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> TokenSet:
        return cls(**json.loads(raw))


class TokenStore(Protocol):
    def load(self) -> TokenSet | None: ...
    def save(self, tokens: TokenSet) -> None: ...
    def clear(self) -> None: ...


class FileTokenStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> TokenSet | None:
        try:
            return TokenSet.from_json(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def save(self, tokens: TokenSet) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        # Create with owner-only permissions before writing the secret (no-op on Windows).
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(tokens.to_json())
        tmp.replace(self._path)

    def clear(self) -> None:
        self._path.unlink(missing_ok=True)


class KeyringTokenStore:
    def load(self) -> TokenSet | None:
        raw = keyring.get_password(_SERVICE, _ACCOUNT)
        return TokenSet.from_json(raw) if raw else None

    def save(self, tokens: TokenSet) -> None:
        keyring.set_password(_SERVICE, _ACCOUNT, tokens.to_json())

    def clear(self) -> None:
        with contextlib.suppress(keyring.errors.PasswordDeleteError):
            keyring.delete_password(_SERVICE, _ACCOUNT)


class FallbackTokenStore:
    """Prefer the keyring; use the file when the keyring backend is unavailable."""

    def __init__(self, primary: TokenStore, fallback: TokenStore) -> None:
        self._primary = primary
        self._fallback = fallback

    def load(self) -> TokenSet | None:
        try:
            tokens = self._primary.load()
        except keyring.errors.KeyringError:
            tokens = None
        return tokens or self._fallback.load()

    def save(self, tokens: TokenSet) -> None:
        try:
            self._primary.save(tokens)
        except keyring.errors.KeyringError:
            self._fallback.save(tokens)
        else:
            self._fallback.clear()

    def clear(self) -> None:
        with contextlib.suppress(keyring.errors.KeyringError):
            self._primary.clear()
        self._fallback.clear()


def default_token_store(data_dir: Path) -> TokenStore:
    file_store = FileTokenStore(data_dir / "tokens.json")
    if os.environ.get("CCFG_TOKEN_STORE") == "file":
        return file_store
    return FallbackTokenStore(KeyringTokenStore(), file_store)
