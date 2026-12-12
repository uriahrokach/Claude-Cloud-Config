"""Use cases: compute policies for callers and accept new layer versions from admins."""

from __future__ import annotations

from jsonschema.protocols import Validator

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
from config_api.domain.schema import schema_errors
from config_api.identity import Principal

ORG_SCOPE_NAME = "default"


class PolicyValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


class PolicyService:
    def __init__(self, repository: PolicyRepository, validator: Validator) -> None:
        self._repository = repository
        self._validator = validator

    async def baseline(self) -> MergeResult:
        """The org layer alone: what every machine gets, logged in or not."""
        org = await self._org_layer()
        return merge_layers([org] if org else [])

    async def effective(self, principal: Principal) -> MergeResult:
        org = await self._org_layer()
        groups = [
            row.to_domain() for row in await self._repository.latest_for_groups(principal.groups)
        ]
        layers = order_layers([*([org] if org else []), *groups])
        return merge_layers(layers)

    async def save_layer(self, layer: PolicyLayer, author: str) -> PolicyLayerRow:
        errors = [
            f"{key}: managed by the bootstrap file" for key in find_forbidden_keys(layer.settings)
        ]
        errors += schema_errors(self._validator, layer.settings)
        if layer.scope_type is ScopeType.GROUP:
            org = await self._org_layer()
            if org is not None:
                errors += [
                    f"{path}: locked by the org policy"
                    for path in find_lock_conflicts(layer.settings, org.locks)
                ]
        if errors:
            raise PolicyValidationError(errors)
        return await self._repository.add_version(layer, created_by=author)

    async def _org_layer(self) -> PolicyLayer | None:
        row = await self._repository.latest(ScopeType.ORG, ORG_SCOPE_NAME)
        return row.to_domain() if row else None
