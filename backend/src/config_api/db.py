"""Persistence. Policy layers are append-only: every change is a new version, which gives
history, audit and rollback for free."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, UniqueConstraint, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from config_api.domain.policy import PolicyLayer, ScopeType

JsonType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class PolicyLayerRow(Base):
    __tablename__ = "policy_layers"
    __table_args__ = (UniqueConstraint("scope_type", "scope_name", "version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope_type: Mapped[str] = mapped_column(String(16), index=True)
    scope_name: Mapped[str] = mapped_column(String(255), index=True)
    version: Mapped[int] = mapped_column(Integer)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    settings: Mapped[dict[str, Any]] = mapped_column(JsonType)
    locks: Mapped[list[str]] = mapped_column(JsonType)
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )

    def to_domain(self) -> PolicyLayer:
        return PolicyLayer(
            scope_type=ScopeType(self.scope_type),
            scope_name=self.scope_name,
            settings=self.settings,
            locks=frozenset(self.locks),
            priority=self.priority,
            version=self.version,
        )


def make_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(database_url, pool_pre_ping=True)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def create_schema(engine: AsyncEngine) -> None:
    # MVP: create tables on startup. Replace with Alembic migrations before the first schema change.
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


class PolicyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def latest(self, scope_type: ScopeType, scope_name: str) -> PolicyLayerRow | None:
        statement = (
            select(PolicyLayerRow)
            .where(PolicyLayerRow.scope_type == scope_type, PolicyLayerRow.scope_name == scope_name)
            .order_by(PolicyLayerRow.version.desc())
            .limit(1)
        )
        return (await self._session.scalars(statement)).first()

    async def latest_for_groups(self, groups: frozenset[str]) -> list[PolicyLayerRow]:
        if not groups:
            return []
        latest_versions = (
            select(PolicyLayerRow.scope_name, func.max(PolicyLayerRow.version).label("version"))
            .where(
                PolicyLayerRow.scope_type == ScopeType.GROUP,
                PolicyLayerRow.scope_name.in_(groups),
            )
            .group_by(PolicyLayerRow.scope_name)
            .subquery()
        )
        statement = select(PolicyLayerRow).join(
            latest_versions,
            (PolicyLayerRow.scope_name == latest_versions.c.scope_name)
            & (PolicyLayerRow.version == latest_versions.c.version)
            & (PolicyLayerRow.scope_type == ScopeType.GROUP),
        )
        return list(await self._session.scalars(statement))

    async def list_latest(self) -> list[PolicyLayerRow]:
        latest_versions = (
            select(
                PolicyLayerRow.scope_type,
                PolicyLayerRow.scope_name,
                func.max(PolicyLayerRow.version).label("version"),
            )
            .group_by(PolicyLayerRow.scope_type, PolicyLayerRow.scope_name)
            .subquery()
        )
        statement = (
            select(PolicyLayerRow)
            .join(
                latest_versions,
                (PolicyLayerRow.scope_type == latest_versions.c.scope_type)
                & (PolicyLayerRow.scope_name == latest_versions.c.scope_name)
                & (PolicyLayerRow.version == latest_versions.c.version),
            )
            .order_by(PolicyLayerRow.scope_type, PolicyLayerRow.scope_name)
        )
        return list(await self._session.scalars(statement))

    async def history(self, scope_type: ScopeType, scope_name: str) -> list[PolicyLayerRow]:
        statement = (
            select(PolicyLayerRow)
            .where(PolicyLayerRow.scope_type == scope_type, PolicyLayerRow.scope_name == scope_name)
            .order_by(PolicyLayerRow.version.desc())
        )
        return list(await self._session.scalars(statement))

    async def add_version(
        self,
        *,
        scope_type: ScopeType,
        scope_name: str,
        settings: dict[str, Any],
        locks: list[str],
        priority: int,
        created_by: str,
    ) -> PolicyLayerRow:
        current = await self.latest(scope_type, scope_name)
        row = PolicyLayerRow(
            scope_type=scope_type,
            scope_name=scope_name,
            version=(current.version + 1) if current else 1,
            priority=priority,
            settings=settings,
            locks=sorted(set(locks)),
            created_by=created_by,
        )
        self._session.add(row)
        await self._session.flush()
        return row
