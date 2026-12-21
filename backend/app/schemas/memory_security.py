"""Memory and multi-agent security API schemas (AG-T061-T065).

The module previously had no `app/api/v1/memory_security.py` router at all -
`KNOWN_LIMITATIONS.md` §4 recorded that honestly - so every mechanism here
(compartments, read/write provenance, contamination verdicts, agent-message
tracing) was reachable only from Python. These schemas plus the matching
router close that gap and, with it, spec §5.4's `/memory-stores` operational
surface and §6.2's "memory and multi-agent risk view".

Note what is deliberately *not* here: raw memory content. A write submits
content so the platform can hash and scan it, but nothing ever reads it
back out over HTTP - `MemoryProvenanceRecordRead` exposes the digest and the
verdict, never the text. That is §2.2's "storing complete prompts or
sensitive content when hashes, labels or redacted excerpts are sufficient"
applied to this module.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.memory_security.enums import MemoryOperation, MemoryTier
from app.domain.registry.enums import TrustState


class MemoryCompartmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_store_registry_entry_id: uuid.UUID
    tier: MemoryTier
    task_id: str = Field(min_length=1, max_length=255)
    owner: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=255)


class MemoryCompartmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    memory_store_registry_entry_id: uuid.UUID
    tier: MemoryTier
    task_id: str
    owner: str
    name: str


class MemoryProvenanceRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    compartment_id: uuid.UUID
    operation: MemoryOperation
    agent_id: uuid.UUID
    session_id: uuid.UUID
    purpose: str
    policy_version: str
    #: SHA-256 of the content, never the content itself.
    content_digest: str
    quarantined: bool
    reason_codes: list[str]


class MemoryWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    compartment_id: uuid.UUID
    requesting_task_id: str = Field(min_length=1, max_length=255)
    agent_id: uuid.UUID
    session_id: uuid.UUID
    purpose: str = Field(min_length=1, max_length=1000)
    #: Scanned and hashed, then discarded - see the module docstring.
    content: str = Field(max_length=100_000)
    source_trust_state: TrustState
    has_signature: bool = False


class MemoryReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    compartment_id: uuid.UUID
    requesting_task_id: str = Field(min_length=1, max_length=255)
    agent_id: uuid.UUID
    session_id: uuid.UUID
    purpose: str = Field(min_length=1, max_length=1000)
    content: str = Field(max_length=100_000)


class MemoryWriteResponse(BaseModel):
    """The provenance row plus the contamination verdict that produced its
    `quarantined` flag - returned together so a caller never has to infer
    *why* a write was quarantined from the flag alone."""

    model_config = ConfigDict(extra="forbid")

    record: MemoryProvenanceRecordRead
    quarantined: bool
    reason_codes: list[str]


class AgentMessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sender_agent_id: uuid.UUID
    receiver_agent_id: uuid.UUID
    task_id: str = Field(min_length=1, max_length=255)
    session_id: uuid.UUID
    data_classes: list[str] = Field(default_factory=list)


class AgentMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    sender_agent_id: uuid.UUID
    receiver_agent_id: uuid.UUID
    task_id: str
    session_id: uuid.UUID
    data_classes: list[str]
    sent_at: datetime


__all__ = [
    "AgentMessageCreate",
    "AgentMessageRead",
    "MemoryCompartmentCreate",
    "MemoryCompartmentRead",
    "MemoryProvenanceRecordRead",
    "MemoryReadRequest",
    "MemoryWriteRequest",
    "MemoryWriteResponse",
]
