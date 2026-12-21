"""Controlled vocabularies for the audit trail (spec §8.5).

The specification names exactly what must be audited:

> "Audit authentication, permission changes, connector changes, policy/rule
> changes, evidence access, exports, approvals, state-changing actions and
> administrative operations."

`AuditAction` is that list, one member per named category, so a reviewer can
answer "show me every policy change this quarter" with a single indexed
equality filter instead of a `LIKE` over free text. Adding a member is a
compatible change; renaming one is not, because stored rows are immutable and
would no longer match their own category.
"""

from __future__ import annotations

from enum import StrEnum


class AuditAction(StrEnum):
    """What class of privileged operation an audit record describes."""

    AUTHENTICATION = "authentication"
    PERMISSION_CHANGE = "permission_change"
    CONNECTOR_CHANGE = "connector_change"
    POLICY_CHANGE = "policy_change"
    EVIDENCE_ACCESS = "evidence_access"
    EXPORT = "export"
    APPROVAL = "approval"
    STATE_CHANGE = "state_change"
    ADMINISTRATIVE = "administrative"


class AuditResult(StrEnum):
    """Whether the audited operation succeeded.

    Denials are audited as deliberately as successes: "who was refused what"
    is the half of an audit trail an incident responder actually needs, and
    omitting it would make a series of probing attempts invisible.
    """

    SUCCESS = "success"
    DENIED = "denied"
    FAILURE = "failure"


__all__ = ["AuditAction", "AuditResult"]
