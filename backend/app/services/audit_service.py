"""Audit trail orchestration (spec §8.5, FR-039).

One `record()` entry point every privileged call site funnels through, so
the shape of an audit row - and the redaction contract on its change summary
- is decided once here rather than re-derived per module.

Two things this service does on the caller's behalf, because forgetting
either is the usual way an audit trail becomes useless:

- **Stamps request/correlation ids** from the ambient request context, so an
  auditor can join an audit row to the exact HTTP request and to the wider
  gateway -> API -> worker trace without every call site remembering to
  thread them through.
- **Runs the change summary through the DLP scanner.** Call sites are
  expected to pass safe summaries already (see `AuditRecord`'s docstring),
  but this is defense in depth: a secret that reaches an append-only,
  long-retention table cannot be edited out afterwards, so it must not get
  in. The same `redact_leaks` scanner AG-T067 uses for output DLP is reused
  rather than a second, divergent pattern set.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.observability import current_correlation_id, current_request_id
from app.core.org_scope import OrganizationScope
from app.core.pagination import PageParams
from app.domain.audit.enums import AuditAction, AuditResult
from app.domain.audit.models import AuditRecord
from app.domain.output_validation.dlp_scan import redact_leaks
from app.repositories.audit_repository import AuditRecordRepository
from app.security.principal import AuthenticatedPrincipal

#: Cap on one audit row's change summary. An audit table only ever grows, so
#: an unbounded JSON blob per row is a storage and review problem; summaries
#: are meant to be field names and coarse values, not payloads.
MAX_SUMMARY_VALUE_LENGTH = 512


def _safe_value(value: object) -> Any:
    """Coerce one change-summary value into something safe and bounded."""
    if value is None or isinstance(value, bool | int | float):
        return value
    text = value if isinstance(value, str) else str(value)
    redacted = redact_leaks(text)
    if len(redacted) > MAX_SUMMARY_VALUE_LENGTH:
        return redacted[:MAX_SUMMARY_VALUE_LENGTH] + "...[truncated]"
    return redacted


def _safe_summary(summary: dict[str, object] | None) -> dict[str, Any]:
    if not summary:
        return {}
    return {str(key): _safe_value(value) for key, value in summary.items()}


def record(
    session: Session,
    scope: OrganizationScope,
    *,
    actor: str,
    action: AuditAction,
    target_type: str,
    target_id: uuid.UUID | str | None = None,
    result: AuditResult = AuditResult.SUCCESS,
    reason: str | None = None,
    actor_email: str | None = None,
    change_summary: dict[str, object] | None = None,
) -> AuditRecord:
    """Append one audit record. Never raises for a caller's benefit - an
    audit write that fails should fail the surrounding transaction, because
    silently losing the audit trail of a privileged action is worse than
    failing the action itself."""
    entry = AuditRecord(
        actor=actor,
        actor_email=actor_email,
        action=action.value,
        target_type=target_type,
        target_id=None if target_id is None else str(target_id),
        result=result.value,
        reason=reason,
        request_id=current_request_id(),
        correlation_id=current_correlation_id(),
        change_summary=_safe_summary(change_summary),
    )
    return AuditRecordRepository(session, scope).add(entry)


def record_for_principal(
    session: Session,
    scope: OrganizationScope,
    principal: AuthenticatedPrincipal,
    *,
    action: AuditAction,
    target_type: str,
    target_id: uuid.UUID | str | None = None,
    result: AuditResult = AuditResult.SUCCESS,
    reason: str | None = None,
    change_summary: dict[str, object] | None = None,
) -> AuditRecord:
    """`record()` with the actor fields taken from the authenticated
    principal - the form nearly every router uses."""
    return record(
        session,
        scope,
        actor=principal.subject,
        actor_email=principal.email,
        action=action,
        target_type=target_type,
        target_id=target_id,
        result=result,
        reason=reason,
        change_summary=change_summary,
    )


def record_denial_and_commit(
    session: Session,
    scope: OrganizationScope,
    principal: AuthenticatedPrincipal,
    *,
    action: AuditAction,
    target_type: str,
    target_id: uuid.UUID | str | None = None,
    reason: str | None = None,
    change_summary: dict[str, object] | None = None,
) -> AuditRecord:
    """Persist a *denial* audit record in its own committed transaction.

    A denied request ends in an exception, and `get_db` rolls the request's
    transaction back when that happens - which would discard an audit row
    written on the ordinary session and leave no trace of the refusal. That
    is precisely the record an incident responder needs, so it must survive
    the failure of the request that produced it.

    The rollback *before* writing is deliberate: it discards anything the
    failing operation may have staged, so this transaction commits the audit
    record and nothing else. Callers invoke this immediately before raising.
    """
    session.rollback()
    entry = record(
        session,
        scope,
        actor=principal.subject,
        actor_email=principal.email,
        action=action,
        target_type=target_type,
        target_id=target_id,
        result=AuditResult.DENIED,
        reason=reason,
        change_summary=change_summary,
    )
    session.commit()
    return entry


def page_audit_records(
    session: Session,
    scope: OrganizationScope,
    params: PageParams,
    *,
    action: AuditAction | None = None,
    result: AuditResult | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    correlation_id: str | None = None,
) -> tuple[list[AuditRecord], int]:
    return AuditRecordRepository(session, scope).page_filtered(
        params,
        action=None if action is None else action.value,
        result=None if result is None else result.value,
        target_type=target_type,
        target_id=target_id,
        correlation_id=correlation_id,
    )


def list_for_target(
    session: Session,
    scope: OrganizationScope,
    target_type: str,
    target_id: uuid.UUID | str,
) -> list[AuditRecord]:
    return AuditRecordRepository(session, scope).list_for_target(target_type, target_id)


__all__ = [
    "MAX_SUMMARY_VALUE_LENGTH",
    "list_for_target",
    "page_audit_records",
    "record",
    "record_denial_and_commit",
    "record_for_principal",
]
