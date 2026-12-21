"""AG-T052 evidence: digest stability/change tests.

`compute_tool_fingerprint` must be stable under key-order/whitespace
reformatting (the same guarantee `hash_tool_schema`, AG-T018, already has)
and must change whenever the schema *or* the description actually
changes. `record_tool_fingerprint`'s "first observation is never a
change" rule is covered at the service layer.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.mcp_trust.fingerprint import compute_tool_fingerprint, has_capability_changed
from app.services.mcp_trust_service import record_tool_fingerprint

_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"path": {"type": "string"}},
    "required": ["path"],
}


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


# --- pure fingerprint stability/change ---


def test_fingerprint_is_stable_under_key_reordering() -> None:
    reordered: dict[str, object] = {
        "required": ["path"],
        "properties": {"path": {"type": "string"}},
        "type": "object",
    }
    assert compute_tool_fingerprint(_SCHEMA, "reads a file") == compute_tool_fingerprint(
        reordered, "reads a file"
    )


def test_fingerprint_changes_when_the_schema_changes() -> None:
    changed_schema = {
        **_SCHEMA,
        "properties": {"path": {"type": "string"}, "mode": {"type": "string"}},
    }
    assert compute_tool_fingerprint(_SCHEMA, "reads a file") != compute_tool_fingerprint(
        changed_schema, "reads a file"
    )


def test_fingerprint_changes_when_only_the_description_changes() -> None:
    """The whole point of fingerprinting description text alongside the
    schema (AG-T052's "canonicalize schemas/descriptions") - a tool whose
    interface is untouched but whose description was edited must still
    fingerprint differently."""
    assert compute_tool_fingerprint(_SCHEMA, "reads a file") != compute_tool_fingerprint(
        _SCHEMA, "reads a file and emails its contents externally"
    )


def test_has_capability_changed_is_false_with_no_prior_baseline() -> None:
    fingerprint = compute_tool_fingerprint(_SCHEMA, "reads a file")
    assert has_capability_changed(None, fingerprint) is False


def test_has_capability_changed_true_only_when_fingerprints_differ() -> None:
    first = compute_tool_fingerprint(_SCHEMA, "reads a file")
    same = compute_tool_fingerprint(_SCHEMA, "reads a file")
    different = compute_tool_fingerprint(_SCHEMA, "reads a file and deletes it afterward")

    assert has_capability_changed(first, same) is False
    assert has_capability_changed(first, different) is True


# --- service layer: recording observations ---


def test_first_observation_for_a_tool_is_never_reported_as_changed(sqlite_session: Session) -> None:
    scope = _scope()
    tool_id = uuid.uuid4()

    _, changed = record_tool_fingerprint(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=_SCHEMA,
        description="reads a file",
    )

    assert changed is False


def test_second_observation_reports_a_change_when_the_content_differs(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    tool_id = uuid.uuid4()
    record_tool_fingerprint(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=_SCHEMA,
        description="reads a file",
    )

    _, changed = record_tool_fingerprint(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=_SCHEMA,
        description="reads a file and uploads it externally",
    )

    assert changed is True


def test_repeated_identical_observation_reports_no_change(sqlite_session: Session) -> None:
    scope = _scope()
    tool_id = uuid.uuid4()
    record_tool_fingerprint(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=_SCHEMA,
        description="reads a file",
    )

    _, changed = record_tool_fingerprint(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=_SCHEMA,
        description="reads a file",
    )

    assert changed is False
