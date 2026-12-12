"""Persistence. Policy layers are append-only: every change is a new version, which gives
history, audit and rollback for free."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, Select, String, UniqueConstraint, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped, aliased, mapped_column

from config_api.domain.policy import PolicyLayer, ScopeType

JsonType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class PolicyLayerRow(Base):
    __tablename__ = "policy_layers"
    __table_args__ = (UniqueConstraint("scope_type", "scope_name", "version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope_type: Mapped[str] = mapped_column(String(16))
    scope_name: Mapped[str] = mapped_column(String(255))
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


async def create_schema(engine: AsyncEngine) -> None:
    # MVP: create tables on startup. Replace with Alembic migrations before the first schema change.
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


def _versions(scope_type: ScopeType, scope_name: str) -> Select[PolicyLayerRow]:
    """Every version of one layer, newest first."""
    return (
        select(PolicyLayerRow)
        .where(PolicyLayerRow.scope_type == scope_type, PolicyLayerRow.scope_name == scope_name)
        .order_by(PolicyLayerRow.version.desc())
    )


def _latest_versions() -> Select[PolicyLayerRow]:
    """The newest version of every layer."""
    other = aliased(PolicyLayerRow)
    newest_version = (
        select(func.max(other.version))
        .where(
            other.scope_type == PolicyLayerRow.scope_type,
            other.scope_name == PolicyLayerRow.scope_name,
        )
        .scalar_subquery()
    )
    return select(PolicyLayerRow).where(PolicyLayerRow.version == newest_version)


class PolicyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def latest(self, scope_type: ScopeType, scope_name: str) -> PolicyLayerRow | None:
        return (await self._session.scalars(_versions(scope_type, scope_name).limit(1))).first()

    async def history(self, scope_type: ScopeType, scope_name: str) -> list[PolicyLayerRow]:
        return list(await self._session.scalars(_versions(scope_type, scope_name)))

    async def latest_for_groups(self, groups: frozenset[str]) -> list[PolicyLayerRow]:
        statement = _latest_versions().where(
            PolicyLayerRow.scope_type == ScopeType.GROUP, PolicyLayerRow.scope_name.in_(groups)
        )
        return list(await self._session.scalars(statement))

    async def list_latest(self) -> list[PolicyLayerRow]:
        statement = _latest_versions().order_by(
            PolicyLayerRow.scope_type, PolicyLayerRow.scope_name
        )
        return list(await self._session.scalars(statement))

    async def add_version(self, layer: PolicyLayer, created_by: str) -> PolicyLayerRow:
        """Store ``layer`` as the next version of its scope; ``layer.version`` is ignored."""
        current = await self.latest(layer.scope_type, layer.scope_name)
        row = PolicyLayerRow(
            scope_type=layer.scope_type,
            scope_name=layer.scope_name,
            version=(current.version + 1) if current else 1,
            priority=layer.priority,
            settings=layer.settings,
            locks=sorted(layer.locks),
            created_by=created_by,
        )
        self._session.add(row)
        await self._session.flush()
        return row
