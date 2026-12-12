"""HTTP routes. Thin: parse, call a service, shape the response."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from config_api.api.deps import AdminDep, PolicyServiceDep, PrincipalDep, SessionDep
from config_api.api.schemas import ClientConfig, LayerIn, LayerOut, Me, PolicyEnvelope
from config_api.db import PolicyRepository
from config_api.domain.policy import ScopeType
from config_api.services import ORG_SCOPE_NAME, ComputedPolicy, PolicyValidationError

public = APIRouter(tags=["public"])
user = APIRouter(prefix="/v1", tags=["user"])
admin = APIRouter(prefix="/v1/admin", tags=["admin"])


@public.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@public.get("/v1/client-config", response_model=ClientConfig, response_model_by_alias=True)
async def client_config(request: Request) -> ClientConfig:
    settings = request.app.state.settings
    return ClientConfig(
        oidc_issuer=settings.oidc_issuer,
        oidc_client_id=settings.oidc_client_id,
        oidc_audience=settings.oidc_audience,
    )


@public.get("/v1/policy/baseline", response_model=PolicyEnvelope, response_model_by_alias=True)
async def baseline(service: PolicyServiceDep) -> PolicyEnvelope:
    return _envelope(await service.baseline())


@user.get("/policy/effective", response_model=PolicyEnvelope, response_model_by_alias=True)
async def effective(service: PolicyServiceDep, principal: PrincipalDep) -> PolicyEnvelope:
    return _envelope(await service.effective(principal))


@user.get("/me", response_model=Me, response_model_by_alias=True)
async def me(request: Request, principal: PrincipalDep) -> Me:
    return Me(
        username=principal.username,
        groups=sorted(principal.groups),
        is_admin=request.app.state.settings.admin_group in principal.groups,
    )


@admin.get("/policies", response_model=list[LayerOut], response_model_by_alias=True)
async def list_policies(session: SessionDep, _: AdminDep) -> list[LayerOut]:
    rows = await PolicyRepository(session).list_latest()
    return [LayerOut.model_validate(row) for row in rows]


@admin.get("/policies/org", response_model=list[LayerOut], response_model_by_alias=True)
async def org_history(session: SessionDep, _: AdminDep) -> list[LayerOut]:
    rows = await PolicyRepository(session).history(ScopeType.ORG, ORG_SCOPE_NAME)
    return [LayerOut.model_validate(row) for row in rows]


@admin.put("/policies/org", response_model=LayerOut, response_model_by_alias=True)
async def put_org(body: LayerIn, service: PolicyServiceDep, principal: AdminDep) -> LayerOut:
    return await _save(service, ScopeType.ORG, ORG_SCOPE_NAME, body, principal.username)


@admin.get("/policies/groups/{name}", response_model=list[LayerOut], response_model_by_alias=True)
async def group_history(name: str, session: SessionDep, _: AdminDep) -> list[LayerOut]:
    rows = await PolicyRepository(session).history(ScopeType.GROUP, name)
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no policy for group {name!r}")
    return [LayerOut.model_validate(row) for row in rows]


@admin.put("/policies/groups/{name}", response_model=LayerOut, response_model_by_alias=True)
async def put_group(
    name: str, body: LayerIn, service: PolicyServiceDep, principal: AdminDep
) -> LayerOut:
    return await _save(service, ScopeType.GROUP, name, body, principal.username)


async def _save(
    service: PolicyServiceDep, scope_type: ScopeType, name: str, body: LayerIn, author: str
) -> LayerOut:
    try:
        row = await service.save_layer(
            scope_type=scope_type,
            scope_name=name,
            settings=body.settings,
            locks=body.locks,
            priority=body.priority,
            author=author,
        )
    except PolicyValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, exc.errors) from exc
    return LayerOut.model_validate(row)


def _envelope(policy: ComputedPolicy) -> PolicyEnvelope:
    return PolicyEnvelope(
        managed_settings=policy.settings,
        version=policy.version,
        sources=policy.sources,
        ignored=policy.ignored,
    )
