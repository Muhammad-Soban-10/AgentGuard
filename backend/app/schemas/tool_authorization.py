"""Tool authorization API schemas (AG-T060; ADR-0001's `app/schemas/`).

Three request shapes, one per endpoint (`app/api/v1/tool_authorization.py`):

- `RiskProfileCreateRequest` (AG-T054) - registers a tool's risk metadata.
- `ToolChangeAlertRequest` (AG-T052-T053) - the "trust diffs" evidence:
  submits a fresh schema/description observation for a tool and reports
  whether it changed and, if the tool has an owning MCP server, whether
  that server's trust was downgraded.
- `ToolAuthorizationEvaluateRequest` (AG-T055-T058) - the "decision
  viewer"/"blocked and approved examples" evidence: submits one tool-call
  attempt and returns its full canonicalized-request/classification/
  decision/explanation. Deliberately omits `side_effect_class` - the
  router looks that up from the tool's own `ToolRegistryEntry` (AG-T018)
  rather than trusting a caller-supplied duplicate of data the registry
  already owns.

Response bodies reuse the real service/domain models directly where they
are already plain pydantic models (`ToolAuthorizationOutcome`,
`ToolChangeAlert`) - the same "the UI sees exactly what the domain logic
produced" principle AG-T045's schemas already established. `ToolRiskProfile`
is a SQLAlchemy ORM entity, not a pydantic model, so it cannot serve as a
FastAPI `response_model` directly; `ToolRiskProfileRead` below is the same
`_ReadBase`-style `from_attributes` read shape `app/schemas/registry.py`
already uses for every other ORM entity.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.registry.enums import DataClass
from app.domain.tool_authorization.enums import Obligation, TargetClass


class RiskProfileCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_registry_entry_id: uuid.UUID
    target_class: TargetClass
    data_classes_accessed: list[DataClass] = Field(default_factory=list, max_length=20)
    reversible: bool
    default_obligations: list[Obligation] = Field(default_factory=list, max_length=20)


class ToolChangeAlertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    tool_registry_entry_id: uuid.UUID
    mcp_server_id: uuid.UUID | None = None
    schema_: dict[str, object] = Field(alias="schema")
    description: str | None = None
    changed_by: str = Field(min_length=1, max_length=255)


class ToolAuthorizationEvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    correlation_id: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=255)
    agent_id: uuid.UUID
    session_id: uuid.UUID
    delegation_grant_id: uuid.UUID | None = None
    tool_registry_entry_id: uuid.UUID
    target: str = Field(min_length=1, max_length=2048)
    arguments: dict[str, object] = Field(default_factory=dict)
    data_classes: list[DataClass] = Field(default_factory=list, max_length=20)


class ToolRiskProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    source_record_id: str | None
    version: int
    tool_registry_entry_id: uuid.UUID
    target_class: TargetClass
    data_classes_accessed: list[str]
    reversible: bool
    default_obligations: list[str]


__all__ = [
    "RiskProfileCreateRequest",
    "ToolAuthorizationEvaluateRequest",
    "ToolChangeAlertRequest",
    "ToolRiskProfileRead",
]
