"""HTTP routes. Thin: parse, call a service, shape the response."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from config_api.api.deps import AdminDep, PolicyServiceDep, PrincipalDep, RepositoryDep
from config_api.api.schemas import ClientConfig, LayerIn, LayerOut, Me, PolicyEnvelope
from config_api.domain.policy import MergeResult, PolicyLayer, ScopeType
from config_api.services import ORG_SCOPE_NAME, PolicyValidationError

public = APIRouter(tags=["public"])
user = APIRouter(prefix="/v1", tags=["user"])
admin = APIRouter(prefix="/v1/admin", tags=["admin"])


@public.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@public.get("/v1/client-config")
async def client_config(request: Request) -> ClientConfig:
    settings = request.app.state.settings
    return ClientConfig(
        oidc_issuer=settings.oidc_issuer,
        oidc_client_id=settings.oidc_client_id,
        oidc_audience=settings.oidc_audience,
    )


@public.get("/v1/policy/baseline")
async def baseline(service: PolicyServiceDep) -> PolicyEnvelope:
    return _envelope(await service.baseline())


@user.get("/policy/effective")
async def effective(service: PolicyServiceDep, principal: PrincipalDep) -> PolicyEnvelope:
    return _envelope(await service.effective(principal))


@user.get("/me")
async def me(request: Request, principal: PrincipalDep) -> Me:
    return Me(
        username=principal.username,
        groups=sorted(principal.groups),
        is_admin=request.app.state.settings.admin_group in principal.groups,
    )


@admin.get("/policies")
async def list_policies(repository: RepositoryDep, _: AdminDep) -> list[LayerOut]:
    rows = await repository.list_latest()
    return [LayerOut.model_validate(row) for row in rows]


@admin.get("/policies/org")
async def org_history(repository: RepositoryDep, _: AdminDep) -> list[LayerOut]:
    rows = await repository.history(ScopeType.ORG, ORG_SCOPE_NAME)
    return [LayerOut.model_validate(row) for row in rows]


@admin.put("/policies/org")
async def put_org(body: LayerIn, service: PolicyServiceDep, principal: AdminDep) -> LayerOut:
    return await _save(service, ScopeType.ORG, ORG_SCOPE_NAME, body, principal.username)


@admin.get("/policies/groups/{name}")
async def group_history(name: str, repository: RepositoryDep, _: AdminDep) -> list[LayerOut]:
    rows = await repository.history(ScopeType.GROUP, name)
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no policy for group {name!r}")
    return [LayerOut.model_validate(row) for row in rows]


@admin.put("/policies/groups/{name}")
async def put_group(
    name: str, body: LayerIn, service: PolicyServiceDep, principal: AdminDep
) -> LayerOut:
    return await _save(service, ScopeType.GROUP, name, body, principal.username)


async def _save(
    service: PolicyServiceDep, scope_type: ScopeType, name: str, body: LayerIn, author: str
) -> LayerOut:
    layer = PolicyLayer(
        scope_type=scope_type,
        scope_name=name,
        settings=body.settings,
        locks=frozenset(body.locks),
        priority=body.priority,
    )
    try:
        row = await service.save_layer(layer, author)
    except PolicyValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, exc.errors) from exc
    return LayerOut.model_validate(row)


def _envelope(result: MergeResult) -> PolicyEnvelope:
    return PolicyEnvelope(
        managed_settings=result.settings,
        version=result.version,
        sources=result.sources,
        ignored=[
            {"path": item.path, "layer": item.layer, "lockedBy": item.locked_by}
            for item in result.ignored
        ],
    )
