"""MCP Trust/Tool Registry entities (AG-T052; spec module 6, ADR-0001).

One entity: `ToolFingerprintRecord`, an append-only history of every
capability-fingerprint observation for one registered tool
(`app.domain.registry.models.ToolRegistryEntry`, AG-T018). `tool_registry_entry_id`
is a bare `Uuid` column, not a SQLAlchemy `ForeignKey` - the same
no-cross-table-FK convention `RegistryRelationship` (AG-T019),
`ProvenanceRecord` (AG-T041), and `AgentSession.agent_id` (AG-T047) all
already use; `app.services.mcp_trust_service` enforces that the referenced
tool actually exists and belongs to the caller's organization, never the
database.

Append-only (never updated in place) so a server's fingerprint history is a
genuine audit trail of every observation, not just the latest one -
`app.repositories.mcp_trust_repository.ToolFingerprintRecordRepository.
latest_for_tool` is what AG-T053's change-alert check reads to find the
most recent prior observation to compare a new one against.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.models import CommonEntityMixin


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ToolFingerprintRecord(CommonEntityMixin, Base):
    """One capability-fingerprint observation for one tool (AG-T052)."""

    __tablename__ = "tool_fingerprint_records"

    tool_registry_entry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


__all__ = ["ToolFingerprintRecord"]
