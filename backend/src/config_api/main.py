"""Application factory and startup wiring."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from config_api.api.routes import admin, public, user
from config_api.db import PolicyRepository, create_schema
from config_api.domain.policy import PolicyLayer, ScopeType
from config_api.domain.schema import load_validator
from config_api.identity import IdentityProvider, OidcIdentityProvider, StaticIdentityProvider
from config_api.services import ORG_SCOPE_NAME, PolicyService
from config_api.settings import Settings

logger = logging.getLogger(__name__)


def build_identity_provider(settings: Settings) -> IdentityProvider:
    match settings.auth_provider:
        case "oidc":
            return OidcIdentityProvider(
                issuer=settings.oidc_issuer,
                audience=settings.oidc_audience,
                jwks_url=settings.oidc_jwks_url,
                groups_claim=settings.oidc_groups_claim,
            )
        case "static":
            if settings.static_tokens_file is None:
                raise ValueError("CCC_STATIC_TOKENS_FILE is required with CCC_AUTH_PROVIDER=static")
            return StaticIdentityProvider(settings.static_tokens_file)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        engine = create_async_engine(settings.database_url, pool_pre_ping=True)
        await create_schema(engine)
        app.state.sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
        await _seed_org_policy(app, settings)
        yield
        await engine.dispose()

    app = FastAPI(title="Claude Cloud Config API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.identity = build_identity_provider(settings)
    app.state.validator = load_validator(settings.settings_schema_file)
    for router in (public, user, admin):
        app.include_router(router)
    return app


async def _seed_org_policy(app: FastAPI, settings: Settings) -> None:
    """Install the org baseline from a file the first time the service starts."""
    if settings.seed_org_policy_file is None:
        return
    async with app.state.sessionmaker() as session, session.begin():
        repository = PolicyRepository(session)
        if await repository.latest(ScopeType.ORG, ORG_SCOPE_NAME) is not None:
            return
        seed = json.loads(settings.seed_org_policy_file.read_text(encoding="utf-8"))
        layer = PolicyLayer(
            scope_type=ScopeType.ORG,
            scope_name=ORG_SCOPE_NAME,
            settings=seed.get("settings", {}),
            locks=frozenset(seed.get("locks", [])),
        )
        await PolicyService(repository, app.state.validator).save_layer(layer, author="seed")
        logger.info("seeded org policy from %s", settings.seed_org_policy_file)
