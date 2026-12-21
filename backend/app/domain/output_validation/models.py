"""Output/DLP/Action Validation entities (AG-T069; spec module 9,
ADR-0001).

One entity: `ActionEffectRecord`, an append-only audit row for every
AG-T069 effect verification - which `ExecutionToken` (AG-T059) it was
checked against, the expected vs. observed effect digests, and whether
they matched. `execution_token_id`/`tool_registry_entry_id` are bare
`Uuid` columns, not FKs - the standing no-cross-table-FK convention."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.models import CommonEntityMixin


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ActionEffectRecord(CommonEntityMixin, Base):
    """One AG-T069 action-effect verification outcome."""

    __tablename__ = "action_effect_records"

    execution_token_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    tool_registry_entry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    expected_effect_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_effect_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    matched: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


__all__ = ["ActionEffectRecord"]
