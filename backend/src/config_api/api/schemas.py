"""HTTP request and response bodies."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class PolicyEnvelope(ApiModel):
    """Shape consumed by ccfg. ``managedSettings`` is passed to Claude Code verbatim."""

    managed_settings: dict[str, Any]
    version: str
    sources: list[str]
    ignored: list[dict[str, str]] = Field(default_factory=list)


class ClientConfig(ApiModel):
    oidc_issuer: str
    oidc_client_id: str
    oidc_audience: str


class Me(ApiModel):
    username: str
    groups: list[str]
    is_admin: bool


class LayerIn(ApiModel):
    settings: dict[str, Any]
    locks: list[str] = Field(default_factory=list)
    priority: int = 0


class LayerOut(ApiModel):
    scope_type: str
    scope_name: str
    version: int
    priority: int
    settings: dict[str, Any]
    locks: list[str]
    created_by: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)
