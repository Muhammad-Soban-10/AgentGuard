"""Tool Authorization/Action Firewall orchestration (AG-T054-T059;
ADR-0001's `app/services/<module>_service.py`).

`authorize_tool_action` is the one call site that ties AG-T055-T058
together into a single decision, the same way
`app.services.prompt_rag_inspection_service.run_inspection` (AG-T045)
already ties AG-T035-T044 together for the other security module: build
the canonical request (T055), classify the raw target/arguments (T056),
evaluate the policy (T057), then resolve human-readable reasons and final
obligations (T058). `issue_execution_token`/`validate_and_consume_token`
(T059) are deliberately separate calls, not folded into
`authorize_tool_action` itself - ADR-0003 is explicit that a token is
"issued only ... after a policy decision," i.e. issuance is a distinct
second step a caller takes *with* an already-computed decision, not
something authorization does unconditionally on every call.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.registry.enums import SideEffectClass
from app.domain.tool_authorization.canonical_request import (
    ToolAuthorizationRequest,
    build_authorization_request,
)
from app.domain.tool_authorization.classification import (
    TargetClassification,
    classify_target_and_arguments,
)
from app.domain.tool_authorization.enums import PolicyAction, TargetClass
from app.domain.tool_authorization.models import ExecutionToken, ToolRiskProfile
from app.domain.tool_authorization.obligations import resolve_obligations
from app.domain.tool_authorization.policy_engine import PolicyDecision, evaluate_tool_policy
from app.domain.tool_authorization.reason_codes import humanize_reason_codes
from app.domain.tool_authorization.token_validation import is_token_usable
from app.repositories.tool_authorization_repository import (
    ExecutionTokenRepository,
    ToolRiskProfileRepository,
)

DEFAULT_TOKEN_TTL_SECONDS = 300

# Per ADR-0003: "Execution tokens ... are issued only by the authorization
# module after a policy decision of allow/sandbox." Any other decision
# (modify, approval, block) must never reach a token.
_TOKEN_ELIGIBLE_ACTIONS: frozenset[PolicyAction] = frozenset(
    {PolicyAction.ALLOW, PolicyAction.SANDBOX}
)


class TokenNotEligibleError(ValueError):
    """Raised by `issue_execution_token` when the supplied decision's
    action is not `allow`/`sandbox` (see ADR-0003)."""


def _utcnow() -> datetime:
    return datetime.now(UTC)


def create_risk_profile(
    session: Session,
    scope: OrganizationScope,
    *,
    tool_registry_entry_id: uuid.UUID,
    target_class: TargetClass,
    data_classes_accessed: list[str],
    reversible: bool,
    default_obligations: list[str],
) -> ToolRiskProfile:
    repo = ToolRiskProfileRepository(session, scope)
    return repo.add(
        ToolRiskProfile(
            tool_registry_entry_id=tool_registry_entry_id,
            target_class=target_class.value,
            data_classes_accessed=list(data_classes_accessed),
            reversible=reversible,
            default_obligations=list(default_obligations),
        )
    )


def get_risk_profile_for_tool(
    session: Session, scope: OrganizationScope, tool_registry_entry_id: uuid.UUID
) -> ToolRiskProfile | None:
    return ToolRiskProfileRepository(session, scope).get_by_tool(tool_registry_entry_id)


class ToolAuthorizationOutcome(BaseModel):
    """The complete result of one `authorize_tool_action` call: the
    canonical request it was decided for, how its target/arguments were
    classified, the raw policy decision, and that decision's
    human-readable explanation and final obligations (AG-T055-T058, all
    in one place)."""

    model_config = ConfigDict(extra="forbid")

    request: ToolAuthorizationRequest
    classification: TargetClassification
    decision: PolicyDecision
    human_reasons: list[str]
    obligations: list[str]


def authorize_tool_action(
    session: Session,
    scope: OrganizationScope,
    *,
    correlation_id: str,
    subject: str,
    agent_id: uuid.UUID,
    session_id: uuid.UUID,
    tool_registry_entry_id: uuid.UUID,
    target: str,
    arguments: dict[str, object],
    side_effect_class: SideEffectClass,
    delegation_grant_id: uuid.UUID | None = None,
    data_classes: list[str] | None = None,
) -> ToolAuthorizationOutcome:
    """Run one tool call through the full firewall pipeline (AG-T055-
    T058). The tool's `ToolRiskProfile` (AG-T054) is looked up fresh; a
    tool with no risk profile yet is treated as `TargetClass.OTHER`,
    non-reversible, and carrying no default obligations - the most
    conservative assumption, never the most permissive one, for a tool
    nobody has profiled."""
    risk_profile = get_risk_profile_for_tool(session, scope, tool_registry_entry_id)
    target_class = TargetClass(risk_profile.target_class) if risk_profile else TargetClass.OTHER
    reversible = risk_profile.reversible if risk_profile else False
    default_obligations = risk_profile.default_obligations if risk_profile else []

    request = build_authorization_request(
        correlation_id=correlation_id,
        subject=subject,
        agent_id=agent_id,
        session_id=session_id,
        delegation_grant_id=delegation_grant_id,
        tool_registry_entry_id=tool_registry_entry_id,
        target=target,
        arguments=arguments,
        data_classes=data_classes,
    )
    classification = classify_target_and_arguments(
        target=target, arguments=arguments, target_class=target_class
    )
    decision = evaluate_tool_policy(
        side_effect_class=side_effect_class,
        reversible=reversible,
        classification=classification,
    )

    return ToolAuthorizationOutcome(
        request=request,
        classification=classification,
        decision=decision,
        human_reasons=humanize_reason_codes(decision.reason_codes),
        obligations=resolve_obligations(decision.action, default_obligations),
    )


def issue_execution_token(
    session: Session,
    scope: OrganizationScope,
    *,
    request: ToolAuthorizationRequest,
    decision: PolicyDecision,
    ttl_seconds: int = DEFAULT_TOKEN_TTL_SECONDS,
    now: datetime | None = None,
) -> ExecutionToken:
    """Issue a short-lived, single-use execution token bound to
    `request`'s tool/target/argument-digest (AG-T059). Raises
    `TokenNotEligibleError` unless `decision.action` is `allow` or
    `sandbox` (ADR-0003) - a caller can never mint a token from a
    `modify`/`approval`/`block` decision."""
    if decision.action not in _TOKEN_ELIGIBLE_ACTIONS:
        raise TokenNotEligibleError(
            f"cannot issue an execution token for a {decision.action.value!r} decision"
        )
    issued_at = now or _utcnow()
    repo = ExecutionTokenRepository(session, scope)
    return repo.add(
        ExecutionToken(
            correlation_id=request.correlation_id,
            tool_registry_entry_id=request.tool_registry_entry_id,
            session_id=request.session_id,
            target=request.target,
            arguments_digest=request.arguments_digest,
            issued_at=issued_at,
            expires_at=issued_at + timedelta(seconds=ttl_seconds),
        )
    )


def validate_and_consume_token(
    session: Session,
    scope: OrganizationScope,
    *,
    token_id: uuid.UUID,
    tool_registry_entry_id: uuid.UUID,
    target: str,
    arguments_digest: str,
    now: datetime | None = None,
) -> bool:
    """Validate an execution token against the exact action it is being
    redeemed for, and consume it atomically on success (AG-T059).
    Returns `False` - never raises - for every failure mode: the token
    does not exist (or belongs to another organization), it is
    expired, it was already consumed (replay), or the presented
    tool/target/argument-digest does not match what the token was issued
    for (tamper). A caller only ever needs to branch on the boolean."""
    resolved_now = now or _utcnow()
    repo = ExecutionTokenRepository(session, scope)
    token = repo.get(token_id)
    if token is None:
        return False
    if not is_token_usable(token.consumed_at, token.expires_at, resolved_now):
        return False
    if (
        token.tool_registry_entry_id != tool_registry_entry_id
        or token.target != target
        or token.arguments_digest != arguments_digest
    ):
        return False

    token.consumed_at = resolved_now
    repo.save(token)
    return True


__all__ = [
    "DEFAULT_TOKEN_TTL_SECONDS",
    "ToolAuthorizationOutcome",
    "TokenNotEligibleError",
    "authorize_tool_action",
    "create_risk_profile",
    "get_risk_profile_for_tool",
    "issue_execution_token",
    "validate_and_consume_token",
]
