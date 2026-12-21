"""Organization/workspace platform models and the shared entity mixin (AG-T005).

`CommonEntityMixin` provides the common fields every organization-owned entity
must have per ADR-0004 / spec §5.3: id, organization_id, timestamps,
source_record_id, evidence_refs, version. The eleven domain modules'
entities (AG-T011 onward, under `backend/app/domain/<module>/`) mix this in
rather than redefining these fields.

`id`/`organization_id` use SQLAlchemy's dialect-portable `Uuid` type (native
UUID on Postgres, CHAR(32) on SQLite) and `evidence_refs` uses the portable
`JSON` type (not Postgres' ARRAY) so these models are unit-testable against an
in-memory SQLite engine today, before AG-T008's Alembic/Postgres baseline
exists, and will run unchanged against the real Postgres backend once it does.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.identifiers import new_id


def _utcnow() -> datetime:
    return datetime.now(UTC)


class CommonEntityMixin:
    """Mandatory common fields for organization-owned entities (spec §5.3)."""

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_id)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
    source_record_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    evidence_refs: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class Organization(Base):
    """The root tenant. Organizations are not themselves organization-scoped —
    everything else in the system is scoped *to* an Organization."""

    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class Workspace(CommonEntityMixin, Base):
    """A named subdivision within an Organization. Organization-owned, so it
    carries the full common mixin and must always be created/queried through
    `OrganizationScope` (app.core.org_scope)."""

    __tablename__ = "workspaces"
    __table_args__ = (UniqueConstraint("organization_id", "slug", name="uq_workspace_org_slug"),)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(255), nullable=False)
