"""SDK self-registration service (AG-T021; ADR-0001's
`app/services/<module>_service.py`).

Lets an AI application/agent register itself (as an `AISystem`) or one of
its own agents (as an `AgentRegistryEntry`) into the registry, reusing the
same Create schemas and repositories the human-admin registry CRUD API
(`app.api.v1.registry`) uses - so a self-registered row goes through
exactly the same governance workflow (PATCH via the admin API, audited via
`RegistryChangeEvent`) once a human reviews it.

The one rule this module enforces that the admin CRUD path does not need
to: self-registration can never set or change an entity's governance state
(`lifecycle_state`/`trust_state`). A new registration always lands as
DRAFT/UNTRUSTED regardless of what the caller's payload claims, and a
re-registration (the same `external_id` seen again, via its
`source_record_id`) only ever updates descriptive fields, never governance
state - promoting an entity out of DRAFT/UNTRUSTED stays an exclusively
human-admin action via the existing PATCH endpoints.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.core.identifiers import build_source_alias
from app.core.org_scope import OrganizationScope
from app.domain.registry.enums import LifecycleState, TrustState
from app.repositories.base import OrganizationScopedRepository
from app.repositories.registry_repository import AgentRegistryRepository, AISystemRepository
from app.schemas.registry import AgentRegistryEntryCreate, AISystemCreate


class SdkRegistrationError(ValueError):
    """Raised for an unknown `entity_type`, or a payload that fails
    validation against the target entity's Create schema."""


@dataclass(slots=True, frozen=True)
class _Handler:
    create_schema: type[BaseModel]
    repository_cls: type[OrganizationScopedRepository[Any]]
    # Fields self-registration must never set or change, even if present in
    # the caller's payload - see this module's docstring.
    governance_fields: frozenset[str]


_HANDLERS: dict[str, _Handler] = {
    "ai_system": _Handler(
        AISystemCreate, AISystemRepository, frozenset({"lifecycle_state", "trust_state"})
    ),
    "agent_registry_entry": _Handler(
        AgentRegistryEntryCreate, AgentRegistryRepository, frozenset({"lifecycle_state"})
    ),
}


def _model_kwargs(payload: BaseModel) -> dict[str, object]:
    return {
        key: (value.value if isinstance(value, Enum) else value)
        for key, value in payload.model_dump().items()
    }


def register_from_sdk(
    session: Session,
    scope: OrganizationScope,
    *,
    entity_type: str,
    external_id: str,
    attributes: dict[str, object],
) -> tuple[Any, bool]:
    """Create or update the caller's self-registered entity.

    Returns `(entity, created)`: `created` is True for a brand-new row,
    False for an update to a row from a prior registration with this
    `external_id`. Raises `SdkRegistrationError` for an unknown
    `entity_type` or a payload that fails Create-schema validation -
    including any downstream `IdentifierError` (e.g. a malformed
    `version_label`), which Pydantic reports as part of the same
    `ValidationError`.
    """
    handler = _HANDLERS.get(entity_type)
    if handler is None:
        allowed = ", ".join(sorted(_HANDLERS))
        raise SdkRegistrationError(f"entity_type {entity_type!r} must be one of: {allowed}")

    try:
        payload = handler.create_schema.model_validate(attributes)
    except ValidationError as exc:
        raise SdkRegistrationError(str(exc)) from exc

    repository = handler.repository_cls(session, scope)
    source_record_id = build_source_alias("sdk_registration", external_id)
    kwargs = _model_kwargs(payload)

    existing = repository.get_by_source_record_id(source_record_id)
    if existing is not None:
        for key, value in kwargs.items():
            if key in handler.governance_fields:
                continue  # never let self-registration change lifecycle/trust state
            setattr(existing, key, value)
        repository.save(existing)
        return existing, False

    for field in handler.governance_fields:
        kwargs.pop(field, None)
    kwargs["source_record_id"] = source_record_id
    if "lifecycle_state" in handler.governance_fields:
        kwargs["lifecycle_state"] = LifecycleState.DRAFT.value
    if "trust_state" in handler.governance_fields:
        kwargs["trust_state"] = TrustState.UNTRUSTED.value

    instance = repository.model(**kwargs)
    repository.add(instance)
    return instance, True


__all__ = ["SdkRegistrationError", "register_from_sdk"]
