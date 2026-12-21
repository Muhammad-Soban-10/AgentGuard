"""Tool Authorization/Action Firewall entities (AG-T054, AG-T059; spec
module 7, ADR-0001).

Two entities:

- `ToolRiskProfile` (AG-T054) - risk metadata *about* a registered tool
  (`app.domain.registry.models.ToolRegistryEntry`, AG-T018), kept as its
  own record rather than added as columns onto `ToolRegistryEntry` itself:
  this metadata belongs to the firewall (module 7), which reasons about
  it, not the base registry (module 1), which merely catalogs the tool -
  the same module-boundary reasoning `ProvenanceRecord` (AG-T041)
  established for RAG documents versus `DataSourceRegistryEntry`
  (AG-T015). One row per tool; `tool_registry_entry_id` is a bare `Uuid`,
  not a foreign key, per the by-now-standard no-cross-table-FK convention.
- `ExecutionToken` (AG-T059) - a short-lived, single-use grant to actually
  invoke one specific tool with one specific target and argument digest.
  "Action-bound, target-bound, arg-digest-bound" (this task's own wording)
  means the token row itself carries `tool_registry_entry_id`, `target`,
  and `arguments_digest`; `app.services.tool_authorization_service.
  validate_and_consume_token` only ever succeeds when a caller's presented
  values match all three exactly - a caller cannot mint a token for one
  action and redeem it against a different target or argument set. Replay
  protection is `consumed_at`: the first successful validation stamps it,
  and every subsequent validation of the same token fails from then on,
  regardless of expiry.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.db import Base
from app.core.identifiers import IdentifierError
from app.core.models import CommonEntityMixin
from app.domain.tool_authorization.enums import TargetClass


def _validate_target_class(value: str) -> str:
    try:
        TargetClass(value)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in TargetClass)
        raise IdentifierError(f"target_class {value!r} must be one of: {allowed}") from exc
    return value


class ToolRiskProfile(CommonEntityMixin, Base):
    """Risk metadata for one registered tool (AG-T054): what kind of
    resource it targets, which data classes it can touch, whether its
    effects are reversible, and the baseline obligations any
    authorization decision for it should carry regardless of the specific
    request (e.g. a financial tool might always carry `notify_owner`)."""

    __tablename__ = "tool_risk_profiles"

    tool_registry_entry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True, unique=True
    )
    target_class: Mapped[str] = mapped_column(String(32), nullable=False)
    data_classes_accessed: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    reversible: Mapped[bool] = mapped_column(Boolean, nullable=False)
    default_obligations: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    @validates("target_class")
    def _validate_target_class_field(self, _key: str, value: str) -> str:
        return _validate_target_class(value)


class ExecutionToken(CommonEntityMixin, Base):
    """A short-lived, single-use execution grant (AG-T059) bound to one
    action + target + argument digest. `consumed_at` is set exactly once,
    by the first successful `validate_and_consume_token` call - see
    module docstring."""

    __tablename__ = "execution_tokens"

    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    tool_registry_entry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    session_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    target: Mapped[str] = mapped_column(String(2048), nullable=False)
    arguments_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = ["ExecutionToken", "ToolRiskProfile"]
