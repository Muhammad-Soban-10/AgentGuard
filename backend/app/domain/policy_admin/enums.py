"""Policy administration vocabulary (AG-T081)."""

from __future__ import annotations

from enum import StrEnum


class PolicyRuleDecision(StrEnum):
    """The decision one policy rule (or a policy document's default) can
    produce - the same four-way vocabulary `fixtures/policies/policy_v1.json`
    (this module's own seed/demo content) already uses, lower-cased to match
    this codebase's other `StrEnum` value conventions (the fixture's own
    `"ALLOW"`/`"REQUIRE_APPROVAL"`/`"REDACT"` spellings are accepted
    case-insensitively by `rule_dsl.parse_policy_content`)."""

    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    REDACT = "redact"
    BLOCK = "block"


class PolicyVersionStatus(StrEnum):
    """A `PolicyVersion`'s lifecycle (AG-T081).

    `DRAFT` -> `ACTIVE` via `policy_admin_service.activate_policy_version`
    (publish); the previously `ACTIVE` version for the same `policy_id` is
    archived (never deleted) when a new one is activated, so a rollback is
    exactly the same operation run again, pointed at an old version number:
    `ACTIVE` -> `ARCHIVED` -> `ACTIVE` again is reactivating an archived
    version, never resurrecting deleted data - the same "recompute, don't
    mutate history" posture `investigation_service.sync_incident_for_session`
    already established for a different lifecycle.
    """

    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


__all__ = ["PolicyRuleDecision", "PolicyVersionStatus"]
