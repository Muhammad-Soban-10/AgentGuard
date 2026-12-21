"""Agent Identity/Delegation/Session Manager entities (AG-T047-T048; spec
module 5 "Agent Identity/Delegation/Session Manager", ADR-0001).

Two entities:

- `AgentSession` (AG-T047) - one row per bounded working session an agent
  runs under: which registered agent (`app.domain.registry.models.
  AgentRegistryEntry`, AG-T014) it is, on whose behalf (`subject`), for
  what (`task`, `purpose`), and when it stops being usable (`expires_at`,
  or earlier via `revoked_at`/`status`). `agent_id` is a bare `Uuid`
  column, not a SQLAlchemy `ForeignKey` - the same no-cross-table-FK
  convention `RegistryRelationship` (AG-T019), `OutboxEntry` (AG-T032) and
  `ProvenanceRecord` (AG-T041) already established; the agent actually
  existing in this organization's registry is a service-layer concern,
  never a DB-level one.
- `DelegationGrant` (AG-T048) - one row per bounded set of permissions
  delegated *to* a session: which `actions` it may take, on which
  `resources`, touching which `data_classes` (values from
  `app.domain.registry.enums.DataClass`), and for how long
  (`valid_from`/`valid_until`). `session_id` is likewise a bare `Uuid`,
  not a FK to `AgentSession` - a session can have zero, one, or many
  grants, and `app.repositories.agent_sessions_repository.
  DelegationGrantRepository.list_for_session` is the structural mechanism
  that finds them, the same "no FK, service/repository enforces the
  relationship" shape `ContextChunk.provenance_record_id` (AG-T042)
  already uses.

Both share `CommonEntityMixin` (AG-T005) and only dialect-portable
`Uuid`/`JSON`/`DateTime`/`String` types, so - like every other module in
this codebase - this module's tests run unchanged against the in-memory
SQLite engine and its migration runs unchanged against real Postgres.

`status` on both entities is a plain `String(32)` holding a `StrEnum`
member's `.value`, not a native Postgres `ENUM` type, for the same
dialect-portability reason `AISystem.lifecycle_state` (AG-T012) uses one;
the `@validates` hooks below are a defense-in-depth backstop against
anything that bypasses the schema/service layer, exactly like
`registry.models._validate_enum_member`'s callers.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import JSON, DateTime, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.db import Base
from app.core.identifiers import IdentifierError
from app.core.models import CommonEntityMixin
from app.domain.agent_sessions.enums import GrantStatus, SessionStatus


def _validate_enum_member(enum_cls: type[StrEnum], field: str, value: str) -> str:
    try:
        enum_cls(value)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in enum_cls)
        raise IdentifierError(f"{field} {value!r} must be one of: {allowed}") from exc
    return value


class AgentSession(CommonEntityMixin, Base):
    """A bounded working session for one registered agent (AG-T047)."""

    __tablename__ = "agent_sessions"

    agent_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    task: Mapped[str] = mapped_column(String(255), nullable=False)
    purpose: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=SessionStatus.ACTIVE.value
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @validates("status")
    def _validate_status(self, _key: str, value: str) -> str:
        return _validate_enum_member(SessionStatus, "status", value)


class DelegationGrant(CommonEntityMixin, Base):
    """A bounded set of permissions delegated to one `AgentSession`
    (AG-T048). `actions`/`resources`/`data_classes` are `JSON` lists rather
    than normalized child tables - like `allowed_agents` elsewhere in this
    codebase (AG-T041's `ProvenanceRecord`), the decision logic that reads
    them (`app.domain.agent_sessions.scope.calculate_effective_scope`)
    always treats a grant's `actions` as one atomic set, never queries into
    it, so a normalized table would add join cost with no matching access
    pattern to justify it."""

    __tablename__ = "delegation_grants"

    session_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    actions: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    resources: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    data_classes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=GrantStatus.ACTIVE.value
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @validates("status")
    def _validate_status(self, _key: str, value: str) -> str:
        return _validate_enum_member(GrantStatus, "status", value)


__all__ = ["AgentSession", "DelegationGrant"]
