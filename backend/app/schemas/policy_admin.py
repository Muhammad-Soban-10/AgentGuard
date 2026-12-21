"""Policy administration API schemas (AG-T081; ADR-0001's `app/schemas/`).

`PolicyVersionRead` is a `from_attributes` read schema over `PolicyVersion`.
`PolicyChangePreview`/`PolicyTestRunSummary`/`PolicyEvaluationResult` are
returned straight from `app.domain.policy_admin.rule_dsl` instead of being
re-wrapped here - already plain pydantic models with no ORM backing, the
same "the UI sees precisely what the domain logic itself produced" reuse
`app.schemas.investigation`'s own docstring already establishes for
`ControlCoverageScore`.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PolicyVersionImportRequest(BaseModel):
    """Import a new draft version of `policy_id` from raw JSON content
    (validated against the DSL by `policy_admin_service.import_policy_
    version` - not re-validated here, so the 422 on bad content always
    comes from one place, `rule_dsl.PolicyContentError`)."""

    model_config = ConfigDict(extra="forbid")

    policy_id: str = Field(min_length=1, max_length=200)
    content: dict[str, object]
    change_summary: str | None = Field(default=None, max_length=1000)


class PolicyVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    policy_id: str
    version: int
    content: dict[str, object]
    status: str
    source: str
    change_summary: str | None
    created_by: str
    activated_at: datetime | None
    test_summary: dict[str, object] | None


class ActivatePolicyVersionRequest(BaseModel):
    """Publish a draft or roll back to an archived version - same request
    shape either way (`policy_admin_service.activate_policy_version` is one
    function for both)."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)


class PolicyEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facts: dict[str, str]


__all__ = [
    "ActivatePolicyVersionRequest",
    "PolicyEvaluationRequest",
    "PolicyVersionImportRequest",
    "PolicyVersionRead",
]
