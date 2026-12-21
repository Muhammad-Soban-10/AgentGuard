"""The append-only audit record (spec §8.5, FR-039).

> "Audit records include actor, organization, action, target type/id,
> timestamp, result, reason, request/correlation ID and safe change summary.
> Audit records are append-only to normal users ... Sensitive values are not
> stored in audit payloads; references and hashes are preferred."

Two design decisions this file makes deliberately:

**Append-only is enforced in code, not left to convention.** SQLAlchemy's
event system rejects any `UPDATE` or `DELETE` against this table from the
application, so an audit row cannot be quietly rewritten by a service that
"fixes" a mistake - a correction is a *new* row referencing the original.
Database-level enforcement (a `REVOKE UPDATE, DELETE` grant for the
application role) is the complementary control an operator applies at
deploy time; `ADMIN_GUIDE.md` documents it. Enforcing it here means the
rule holds even against SQLite in tests, and produces a clear application
error rather than a silent success.

**`change_summary` is a safe summary, never a payload.** Callers pass
already-redacted field names and coarse before/after values (or hashes).
`AuditRecord` does not scan or redact on their behalf - it cannot know which
of an arbitrary dict's values are sensitive - so the contract is stated here
and every call site in `audit_service` honours it.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Index, String, event
from sqlalchemy.orm import Mapped, Mapper, mapped_column

from app.core.db import Base
from app.core.models import CommonEntityMixin


class AuditImmutableError(RuntimeError):
    """Raised when application code attempts to modify or delete an existing
    audit record. Audit history is evidence; it is corrected by appending,
    never by rewriting."""


class AuditRecord(CommonEntityMixin, Base):
    """One privileged operation, recorded once, never modified."""

    __tablename__ = "audit_records"
    __table_args__ = (
        # The three access patterns an auditor actually uses: "everything in
        # this organization, newest first", "every record for this target",
        # and "every record belonging to this request/incident".
        Index("ix_audit_records_org_created", "organization_id", "created_at"),
        Index("ix_audit_records_target", "organization_id", "target_type", "target_id"),
        Index("ix_audit_records_correlation", "organization_id", "correlation_id"),
    )

    #: The authenticated subject (OIDC `sub`), or a service identity. Never a
    #: bare display name - a name is not a stable identifier.
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    #: Why the operation was performed or refused, in operator-readable text.
    reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: Safe change summary: field names plus coarse/hashed values only.
    change_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


@event.listens_for(AuditRecord, "before_update", propagate=True)
def _block_audit_update(_mapper: Mapper[Any], _connection: Any, target: AuditRecord) -> None:
    raise AuditImmutableError(
        f"audit record {target.id} cannot be modified; append a new record instead"
    )


@event.listens_for(AuditRecord, "before_delete", propagate=True)
def _block_audit_delete(_mapper: Mapper[Any], _connection: Any, target: AuditRecord) -> None:
    raise AuditImmutableError(
        f"audit record {target.id} cannot be deleted; audit history is retained per policy"
    )


__all__ = ["AuditImmutableError", "AuditRecord"]
