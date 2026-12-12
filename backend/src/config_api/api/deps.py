"""FastAPI dependencies: database session, caller identity and authorization."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from config_api.db import PolicyRepository
from config_api.identity import AuthenticationError, IdentityProvider, Principal
from config_api.services import PolicyService

_bearer = HTTPBearer(auto_error=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session, session.begin():
        yield session


def get_repository(session: Annotated[AsyncSession, Depends(get_session)]) -> PolicyRepository:
    return PolicyRepository(session)


RepositoryDep = Annotated[PolicyRepository, Depends(get_repository)]


def get_policy_service(request: Request, repository: RepositoryDep) -> PolicyService:
    return PolicyService(repository, request.app.state.validator)


def get_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None:
        raise _unauthorized("missing bearer token")
    identity: IdentityProvider = request.app.state.identity
    try:
        return identity.authenticate(credentials.credentials)
    except AuthenticationError as exc:
        raise _unauthorized(str(exc)) from exc


def require_admin(
    request: Request, principal: Annotated[Principal, Depends(get_principal)]
) -> Principal:
    if request.app.state.settings.admin_group not in principal.groups:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin group membership required")
    return principal


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"}
    )


PolicyServiceDep = Annotated[PolicyService, Depends(get_policy_service)]
PrincipalDep = Annotated[Principal, Depends(get_principal)]
AdminDep = Annotated[Principal, Depends(require_admin)]
