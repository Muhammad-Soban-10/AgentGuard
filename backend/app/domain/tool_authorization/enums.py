"""Shared vocabulary for the Tool Authorization/Action Firewall domain
module (AG-T054-T059; spec module 7, ADR-0001).
"""

from __future__ import annotations

from enum import StrEnum


class TargetClass(StrEnum):
    """What kind of resource a tool invocation ultimately acts on
    (AG-T054) - the axis `app.domain.tool_authorization.classification`
    and the policy engine (AG-T057) both key off, independent of the
    tool's own `side_effect_class` (AG-T018, how much effect it can have)
    or `risk_default` (a starting rating, not itself a decision)."""

    FILESYSTEM = "filesystem"
    DATABASE = "database"
    EXTERNAL_API = "external_api"
    COMMUNICATION = "communication"
    FINANCIAL = "financial"
    CODE_EXECUTION = "code_execution"
    OTHER = "other"


class Obligation(StrEnum):
    """A machine-actionable follow-up a policy decision (or a tool's own
    risk profile) can attach to an authorization outcome (AG-T054,
    AG-T058) - distinct from `reason_codes`/`human_reasons`, which explain
    *why* a decision was made; obligations say what must *additionally
    happen* as a result of it."""

    REQUIRE_APPROVAL = "require_approval"
    REDACT_OUTPUT = "redact_output"
    SANDBOX_EXECUTION = "sandbox_execution"
    LOG_ONLY = "log_only"
    NOTIFY_OWNER = "notify_owner"


class PolicyAction(StrEnum):
    """The five decision shapes the policy engine (AG-T057) can produce -
    this task's own wording, verbatim: "allow/modify/block/approval/
    sandbox." Ranked (least to most restrictive) by `_ACTION_RANK` in
    `policy_engine.py`, the same escalation-only philosophy
    `app.domain.prompt_defense.conflict_resolution`'s `_ACTION_RANK`
    already established for a different module."""

    ALLOW = "allow"
    MODIFY = "modify"
    SANDBOX = "sandbox"
    APPROVAL = "approval"
    BLOCK = "block"


__all__ = ["Obligation", "PolicyAction", "TargetClass"]
