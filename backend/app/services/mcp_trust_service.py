"""MCP Trust/Tool Registry orchestration (AG-T051-T053; ADR-0001's
`app/services/<module>_service.py`).

Three entry points, one per task:

- `transition_mcp_server_trust` (AG-T051) - the only place a caller should
  ever move an `McpServerRegistryEntry.trust_state`: it validates the
  transition against `app.domain.mcp_trust.transitions.
  ALLOWED_TRANSITIONS` *before* calling AG-T017's own
  `update_mcp_server_registry_entry`, so an illegal jump never reaches the
  audit trail as if it were legitimate. Change history/owner attribution
  is AG-T017's existing `RegistryChangeEvent` mechanism - reused, not
  duplicated.
- `record_tool_fingerprint` (AG-T052) - appends one capability-fingerprint
  observation for a tool and reports whether it differs from the tool's
  previous observation.
- `evaluate_tool_change_alert` (AG-T053) - the actual "alert": records a
  new observation, and if it differs from the last one, downgrades the
  tool's owning MCP server's trust state per the versioned policy
  (`app.policies.mcp_trust.downgrade_rules`) - "downgrade trust on
  unexpected schema/metadata changes according to policy," this task's
  own wording.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.mcp_trust.fingerprint import compute_tool_fingerprint, has_capability_changed
from app.domain.mcp_trust.models import ToolFingerprintRecord
from app.domain.mcp_trust.transitions import validate_transition
from app.domain.registry.enums import TrustState
from app.domain.registry.models import McpServerRegistryEntry
from app.policies.mcp_trust.downgrade_rules import (
    TRUST_DOWNGRADE_POLICY_VERSION,
    downgraded_trust_state,
)
from app.repositories.mcp_trust_repository import ToolFingerprintRecordRepository
from app.services import registry_service


def transition_mcp_server_trust(
    session: Session,
    scope: OrganizationScope,
    instance: McpServerRegistryEntry,
    target: TrustState,
    *,
    changed_by: str,
) -> McpServerRegistryEntry:
    """Move `instance.trust_state` to `target`, after validating the
    transition is legal (AG-T051). Raises
    `app.domain.mcp_trust.transitions.IllegalTrustTransition` rather than
    silently applying a forbidden jump."""
    current = TrustState(instance.trust_state)
    validate_transition(current, target)
    return registry_service.update_mcp_server_registry_entry(
        session,
        scope,
        instance,
        {"trust_state": target.value},
        changed_by=changed_by,
    )


def record_tool_fingerprint(
    session: Session,
    scope: OrganizationScope,
    *,
    tool_registry_entry_id: uuid.UUID,
    schema: dict[str, object],
    description: str | None,
) -> tuple[ToolFingerprintRecord, bool]:
    """Compute and persist a new fingerprint observation for one tool
    (AG-T052), returning it alongside whether it differs from that tool's
    previous observation (`False` if this is the tool's first-ever
    observation - see `has_capability_changed`)."""
    repo = ToolFingerprintRecordRepository(session, scope)
    previous = repo.latest_for_tool(tool_registry_entry_id)
    fingerprint = compute_tool_fingerprint(schema, description)
    changed = has_capability_changed(
        previous.fingerprint if previous is not None else None, fingerprint
    )
    record = repo.add(
        ToolFingerprintRecord(
            tool_registry_entry_id=tool_registry_entry_id,
            fingerprint=fingerprint,
        )
    )
    return record, changed


class ToolChangeAlert(BaseModel):
    """The outcome of one AG-T053 change-alert evaluation: whether the
    tool's capability fingerprint changed, and - if it did, and the tool's
    owning MCP server was supplied - whether that server's trust state was
    downgraded as a result, and to what."""

    model_config = ConfigDict(extra="forbid")

    tool_registry_entry_id: uuid.UUID
    changed: bool
    fingerprint: str
    trust_downgraded: bool
    previous_trust_state: str | None = None
    new_trust_state: str | None = None
    policy_version: str | None = None


def evaluate_tool_change_alert(
    session: Session,
    scope: OrganizationScope,
    *,
    tool_registry_entry_id: uuid.UUID,
    schema: dict[str, object],
    description: str | None,
    mcp_server: McpServerRegistryEntry | None,
    changed_by: str,
) -> ToolChangeAlert:
    """Record a new fingerprint observation for a tool and, if it changed
    unexpectedly, downgrade its owning MCP server's trust state per the
    active policy (AG-T053). `mcp_server` is `None` when the tool is not
    (yet) associated with a registered MCP server - a change is still
    recorded and reported, there is simply no server to downgrade."""
    _, changed = record_tool_fingerprint(
        session,
        scope,
        tool_registry_entry_id=tool_registry_entry_id,
        schema=schema,
        description=description,
    )
    fingerprint = compute_tool_fingerprint(schema, description)

    if not changed or mcp_server is None:
        return ToolChangeAlert(
            tool_registry_entry_id=tool_registry_entry_id,
            changed=changed,
            fingerprint=fingerprint,
            trust_downgraded=False,
        )

    previous_trust_state = TrustState(mcp_server.trust_state)
    target_trust_state = downgraded_trust_state(previous_trust_state)
    trust_downgraded = target_trust_state != previous_trust_state
    if trust_downgraded:
        transition_mcp_server_trust(
            session,
            scope,
            mcp_server,
            target_trust_state,
            changed_by=changed_by,
        )

    return ToolChangeAlert(
        tool_registry_entry_id=tool_registry_entry_id,
        changed=changed,
        fingerprint=fingerprint,
        trust_downgraded=trust_downgraded,
        previous_trust_state=previous_trust_state.value,
        new_trust_state=target_trust_state.value,
        policy_version=TRUST_DOWNGRADE_POLICY_VERSION,
    )


__all__ = [
    "ToolChangeAlert",
    "evaluate_tool_change_alert",
    "record_tool_fingerprint",
    "transition_mcp_server_trust",
]
