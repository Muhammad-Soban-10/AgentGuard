"""Audit trail API schemas (spec §8.5).

Read-only by design: there is no `AuditRecordCreate`. Audit rows are written
by `audit_service` as a side effect of the privileged operation they
describe, never posted by a client - a client-writable audit trail is not an
audit trail.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.domain.audit.enums import AuditAction, AuditResult


class AuditRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    actor: str
    actor_email: str | None
    action: AuditAction
    target_type: str
    target_id: str | None
    result: AuditResult
    reason: str | None
    request_id: str | None
    correlation_id: str | None
    change_summary: dict[str, Any]


__all__ = ["AuditRecordRead"]
