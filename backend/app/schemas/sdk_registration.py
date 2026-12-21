"""SDK registration API schemas (AG-T021)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# Kept in sync with app.services.sdk_registration_service's handler map -
# the two entity kinds AG-T021 lets an AI application/agent self-register
# as (an AI system, or one of its agents), rather than all seven registry
# entity kinds AG-T019's graph relates.
SdkEntityType = Literal["ai_system", "agent_registry_entry"]


class SdkRegistrationRequest(BaseModel):
    entity_type: SdkEntityType
    external_id: str = Field(
        min_length=1,
        max_length=255,
        description="This AI application/agent's own id for itself, combined with the "
        "'sdk_registration' namespace into source_record_id (AG-T011's build_source_alias) - "
        "re-registering the same external_id updates the existing row instead of duplicating it.",
    )
    correlation_id: str | None = Field(
        default=None,
        description="Caller-supplied correlation id, validated via "
        "app.core.identifiers.validate_correlation_id before use.",
    )
    attributes: dict[str, object] = Field(
        description="Entity-specific fields, validated against the same Create schema the "
        "human-admin registry API uses (AISystemCreate / AgentRegistryEntryCreate). Any "
        "lifecycle_state/trust_state the caller sends here is ignored - self-registration "
        "always lands as DRAFT/UNTRUSTED (see app.services.sdk_registration_service)."
    )


class SdkRegistrationResponse(BaseModel):
    entity_type: SdkEntityType
    created: bool = Field(
        description="True if this call created a new entity; false if it updated an "
        "existing one from a prior registration with the same external_id."
    )
    entity: dict[str, object]


__all__ = ["SdkEntityType", "SdkRegistrationRequest", "SdkRegistrationResponse"]
