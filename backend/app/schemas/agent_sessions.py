"""Agent session / delegation API schemas (AG-T047-T050, spec §5.4's
`/agent-sessions` and `/delegations` endpoint groups).

These existed only as service functions until now: the whole module was
reachable from Python but not over HTTP, which meant `/api/v1/agent-sessions`
and `/api/v1/delegations` - both named explicitly in §5.4 - had no
implementation. That is what this schema module and `api/v1/agent_sessions.py`
close.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.agent_sessions.enums import GrantStatus, SessionStatus


class AgentSessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: uuid.UUID
    subject: str = Field(min_length=1, max_length=255)
    task: str = Field(min_length=1, max_length=255)
    purpose: str = Field(min_length=1, max_length=1000)
    expires_at: datetime


class AgentSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    agent_id: uuid.UUID
    subject: str
    task: str
    purpose: str
    status: SessionStatus
    expires_at: datetime
    revoked_at: datetime | None
    version: int


class DelegationGrantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: uuid.UUID
    actions: list[str] = Field(min_length=1)
    resources: list[str] = Field(default_factory=list)
    data_classes: list[str] = Field(default_factory=list)
    valid_from: datetime
    valid_until: datetime

    @model_validator(mode="after")
    def _validity_window_must_be_ordered(self) -> DelegationGrantCreate:
        """A grant whose window ends before it begins is never usable, so
        it is a client error at creation time rather than a grant that
        silently authorizes nothing."""
        if self.valid_until <= self.valid_from:
            raise ValueError("valid_until must be strictly after valid_from")
        return self


class DelegationGrantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    session_id: uuid.UUID
    actions: list[str]
    resources: list[str]
    data_classes: list[str]
    valid_from: datetime
    valid_until: datetime
    status: GrantStatus
    revoked_at: datetime | None


class EffectiveScopeRead(BaseModel):
    """The computed effective scope for a session (AG-T049).

    Returned as a sorted list rather than a set so the response is stable
    and diffable between calls - an unordered set would make two identical
    scopes look different in a UI or a test.
    """

    model_config = ConfigDict(extra="forbid")

    session_id: uuid.UUID
    actions: list[str]


__all__ = [
    "AgentSessionCreate",
    "AgentSessionRead",
    "DelegationGrantCreate",
    "DelegationGrantRead",
    "EffectiveScopeRead",
]
