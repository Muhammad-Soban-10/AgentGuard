"""Memory/Multi-Agent Security entities (AG-T061-T062, AG-T065; spec module
8 "Memory/Multi-Agent Security", ADR-0001).

Three entities:

- `MemoryCompartment` (AG-T061) - a partition of a registered memory store
  (`app.domain.registry.models.MemoryStoreRegistryEntry`, AG-T016) scoped to
  one `tier` (short-term/long-term/shared) and one `task_id`. AG-T016's own
  `compartment` column is a free-text label on the registry entry itself
  (what compartment scheme a memory store *uses*); this is the actual
  per-task partition row that scheme produces, the same "registry entry
  describes the asset, a module-specific table tracks its runtime state"
  split AG-T052's `ToolFingerprintRecord` already established relative to
  AG-T018's `ToolRegistryEntry`. `memory_store_registry_entry_id` is a bare
  `Uuid`, not a FK - the standing no-cross-table-FK convention.
- `MemoryProvenanceRecord` (AG-T062) - one row per read or write against a
  compartment: which agent/session performed it, for what purpose, under
  which policy version, and a SHA-256 digest of the content touched
  (`app.domain.memory_security.content_hash.hash_memory_content`) - never
  the raw content itself, the same "digest, not the payload" discipline
  AG-T018's `schema_digest` and AG-T055's `arguments_digest` already use.
  `quarantined`/`reason_codes` record AG-T063's contamination verdict for
  that write at the time it happened (an append-only audit fact, not a
  live flag that could drift from what was actually decided).
- `AgentMessageEvent` (AG-T065) - one identity-bound agent-to-agent message
  event: sender, receiver, the task/session it occurred under, and which
  `app.domain.registry.enums.DataClass` values the message carried.

All three share `CommonEntityMixin` (AG-T005) and only dialect-portable
`Uuid`/`JSON`/`DateTime`/`String` types.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import JSON, Boolean, DateTime, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.db import Base
from app.core.identifiers import IdentifierError
from app.core.models import CommonEntityMixin
from app.domain.memory_security.enums import MemoryOperation, MemoryTier


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _validate_enum_member(enum_cls: type[StrEnum], field: str, value: str) -> str:
    try:
        enum_cls(value)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in enum_cls)
        raise IdentifierError(f"{field} {value!r} must be one of: {allowed}") from exc
    return value


class MemoryCompartment(CommonEntityMixin, Base):
    """A tiered, task-partitioned compartment of a registered memory store
    (AG-T061)."""

    __tablename__ = "memory_compartments"

    memory_store_registry_entry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    tier: Mapped[str] = mapped_column(String(32), nullable=False)
    task_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    @validates("tier")
    def _validate_tier(self, _key: str, value: str) -> str:
        return _validate_enum_member(MemoryTier, "tier", value)


class MemoryProvenanceRecord(CommonEntityMixin, Base):
    """One read or write against a `MemoryCompartment` (AG-T062-T063)."""

    __tablename__ = "memory_provenance_records"

    compartment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    agent_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    session_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    purpose: Mapped[str] = mapped_column(String(1000), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    content_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    quarantined: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    @validates("operation")
    def _validate_operation(self, _key: str, value: str) -> str:
        return _validate_enum_member(MemoryOperation, "operation", value)


class AgentMessageEvent(CommonEntityMixin, Base):
    """One identity-bound agent-to-agent message event (AG-T065)."""

    __tablename__ = "agent_message_events"

    sender_agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    receiver_agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    task_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    session_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    data_classes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


__all__ = ["AgentMessageEvent", "MemoryCompartment", "MemoryProvenanceRecord"]
