"""Service configuration, read from the environment (12-factor)."""

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CCC_", env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./config-api.db"

    # Identity. "oidc" verifies bearer JWTs against the issuer's JWKS;
    # "static" maps fixed tokens to users and is meant for local development only.
    auth_provider: Literal["oidc", "static"] = "oidc"
    oidc_issuer: str = "http://localhost:8080/realms/company"
    # Override when the service reaches the IdP on a different address than clients do.
    oidc_jwks_url: str | None = None
    oidc_audience: str = "config-api"
    oidc_groups_claim: str = "groups"
    # Public client the ccfg helper uses for the device flow. Published to clients.
    oidc_client_id: str = "ccfg"
    static_tokens_file: Path | None = None

    admin_group: str = "claude-admins"

    settings_schema_file: Path | None = None
    seed_org_policy_file: Path | None = None
