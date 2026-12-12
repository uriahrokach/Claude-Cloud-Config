"""Use cases: compute policies for callers and accept new layer versions from admins."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from config_api.db import PolicyLayerRow, PolicyRepository
from config_api.domain.policy import (
    MergeResult,
    PolicyLayer,
    ScopeType,
    find_forbidden_keys,
    find_lock_conflicts,
    merge_layers,
    order_layers,
)
from config_api.domain.schema import SettingsValidator
from config_api.identity import Principal

ORG_SCOPE_NAME = "default"


class PolicyValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass(frozen=True, slots=True)
class ComputedPolicy:
    settings: dict[str, Any]
    version: str
    sources: list[str]
    ignored: list[dict[str, str]]


class PolicyService:
    def __init__(self, repository: PolicyRepository, validator: SettingsValidator) -> None:
        self._repository = repository
        self._validator = validator

    async def baseline(self) -> ComputedPolicy:
        """The org layer alone: what every machine gets, logged in or not."""
        org = await self._org_layer()
        return _computed(merge_layers([org] if org else []))

    async def effective(self, principal: Principal) -> ComputedPolicy:
        org = await self._org_layer()
        groups = [
            row.to_domain() for row in await self._repository.latest_for_groups(principal.groups)
        ]
        layers = order_layers([*([org] if org else []), *groups])
        return _computed(merge_layers(layers))

    async def save_layer(
        self,
        *,
        scope_type: ScopeType,
        scope_name: str,
        settings: dict[str, Any],
        locks: list[str],
        priority: int,
        author: str,
    ) -> PolicyLayerRow:
        errors = [f"{key}: managed by the bootstrap file" for key in find_forbidden_keys(settings)]
        errors += self._validator.errors(settings)
        if scope_type is ScopeType.GROUP:
            org = await self._org_layer()
            if org is not None:
                errors += [
                    f"{path}: locked by the org policy"
                    for path in find_lock_conflicts(settings, org.locks)
                ]
        if errors:
            raise PolicyValidationError(errors)
        return await self._repository.add_version(
            scope_type=scope_type,
            scope_name=scope_name,
            settings=settings,
            locks=locks,
            priority=priority,
            created_by=author,
        )

    async def _org_layer(self) -> PolicyLayer | None:
        row = await self._repository.latest(ScopeType.ORG, ORG_SCOPE_NAME)
        return row.to_domain() if row else None


def _computed(result: MergeResult) -> ComputedPolicy:
    canonical = json.dumps(result.settings, sort_keys=True, separators=(",", ":"))
    return ComputedPolicy(
        settings=result.settings,
        version=hashlib.sha256(canonical.encode()).hexdigest()[:16],
        sources=result.sources,
        ignored=[
            {"path": item.path, "layer": item.layer, "lockedBy": item.locked_by}
            for item in result.ignored
        ],
    )
