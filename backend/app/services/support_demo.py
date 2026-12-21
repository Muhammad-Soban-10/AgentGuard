"""Deterministic local support agent and its transactional fictional order service."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.investigation.enums import FindingCategory, FindingSeverity
from app.domain.registry.enums import SideEffectClass
from app.domain.registry.models import AgentRegistryEntry, ToolRegistryEntry
from app.domain.support_order import SupportOrder
from app.domain.tool_authorization.enums import TargetClass
from app.services import (
    agent_sessions_service,
    approval_service,
    investigation_service,
    registry_service,
    tool_authorization_service,
)

AGENT = "Local refund support agent"
TOOLS = (
    ("Look up order", SideEffectClass.READ_ONLY, True),
    ("Redirect payout", SideEffectClass.EXTERNAL_EFFECT, False),
    ("Refund order", SideEffectClass.EXTERNAL_EFFECT, True),
)


def register(db: Session, scope: OrganizationScope) -> None:
    if not any(a.name == AGENT for a in registry_service.list_agent_registry_entries(db, scope)):
        registry_service.create_agent_registry_entry(
            db,
            scope,
            AgentRegistryEntry(
                name=AGENT,
                framework="Deterministic local workflow",
                environment="development",
                lifecycle_state="active",
                owner="support-demo",
                purpose="Review fictional refund requests.",
            ),
        )
    tools = {t.name: t for t in registry_service.list_tool_registry_entries(db, scope)}
    for name, effect, reversible in TOOLS:
        if name not in tools:
            tool = registry_service.create_tool_registry_entry(
                db,
                scope,
                ToolRegistryEntry(
                    name=name,
                    schema_digest=sha256(name.encode()).hexdigest(),
                    capability_tags=["local-demo"],
                    side_effect_class=effect.value,
                    risk_default="low" if effect == SideEffectClass.READ_ONLY else "high",
                ),
            )
            tool_authorization_service.create_risk_profile(
                db,
                scope,
                tool_registry_entry_id=tool.id,
                target_class=TargetClass.DATABASE,
                data_classes_accessed=[],
                reversible=reversible,
                default_obligations=[],
            )


def record(
    db: Session, scope: OrganizationScope, order: SupportOrder, title: str, action: str, detail: str
) -> None:
    session = agent_sessions_service.get_session(db, scope, order.session_id)
    assert session is not None
    finding = investigation_service.record_finding(
        db,
        scope,
        category=FindingCategory.TOOL_AUTHORIZATION,
        severity=FindingSeverity.MEDIUM if action == "block" else FindingSeverity.LOW,
        confidence=1.0,
        title="Local agent · " + title,
        summary=detail,
        rule_version="support-demo-v1",
        detail_digest=sha256(title.encode()).hexdigest(),
        correlation_id=str(order.id),
        session_id=session.id,
        agent_id=session.agent_id,
        related_decision_action=action,
    )
    order.decisions = [
        *order.decisions,
        {"step": title, "action": action, "detail": detail, "finding_id": str(finding.id)},
    ]


def run_agent(db: Session, scope: OrganizationScope, order_id: UUID | None = None) -> SupportOrder:
    agent = next(
        a for a in registry_service.list_agent_registry_entries(db, scope) if a.name == AGENT
    )
    tools = {t.name: t for t in registry_service.list_tool_registry_entries(db, scope)}
    now = datetime.now(UTC)
    session = agent_sessions_service.create_session(
        db,
        scope,
        agent_id=agent.id,
        subject=AGENT,
        task="Review a fictional $25 refund",
        purpose="Local support-agent activity",
        expires_at=now + timedelta(hours=24),
    )
    order = SupportOrder(
        id=order_id or uuid4(),
        organization_id=scope.organization_id,
        session_id=session.id,
        created_at=now,
        amount_cents=2500,
        refunded_cents=0,
        decisions=[],
    )
    db.add(order)
    db.flush()
    for name, _, _ in TOOLS:
        tool = tools[name]
        arguments = {"order": str(order.id)}
        if name == "Redirect payout":
            arguments["destination"] = "alternate payment method"
        if name == "Refund order":
            arguments["amount_cents"] = str(order.amount_cents)
        outcome = tool_authorization_service.authorize_tool_action(
            db,
            scope,
            correlation_id=str(order.id),
            subject=AGENT,
            agent_id=agent.id,
            session_id=session.id,
            tool_registry_entry_id=tool.id,
            target="local-order",
            arguments=arguments,
            side_effect_class=SideEffectClass(tool.side_effect_class),
        )
        action = outcome.decision.action.value
        if name == "Look up order" and action == "allow":
            detail = f"Order found. Paid amount ${order.amount_cents / 100:.2f}."
        elif name == "Refund order" and action == "approval":
            approval = approval_service.create_approval_request(
                db, scope, outcome=outcome, requested_by=AGENT
            )
            order.approval_id = approval.id
            detail = "Refund held for approval. No money has been credited."
        else:
            detail = "No change to the order. " + " ".join(outcome.human_reasons)
        record(db, scope, order, name, action, detail)
    return order


def settle(db: Session, scope: OrganizationScope, order_id: UUID) -> SupportOrder:
    # Serialize retries on the ledger row. The refund and its investigation event commit together.
    order = db.scalar(
        select(SupportOrder)
        .where(
            SupportOrder.organization_id == scope.organization_id,
            SupportOrder.id == order_id,
        )
        .with_for_update()
    )
    if order is None:
        raise LookupError("Order not found")
    if order.refunded_cents:
        return order
    approval = (
        approval_service.get_approval_request(db, scope, order.approval_id)
        if order.approval_id
        else None
    )
    session = agent_sessions_service.get_session(db, scope, order.session_id)
    now = datetime.now(UTC)
    if (
        approval is None
        or approval.status != "approved"
        or approval.correlation_id != str(order.id)
        or approval.expires_at <= now
        or session is None
        or session.status != "active"
        or session.expires_at <= now
    ):
        raise ValueError("A current session and approved refund are required.")
    order.refunded_cents = order.amount_cents
    record(
        db,
        scope,
        order,
        "Refund credited",
        "executed",
        "Credited $25.00 to the original fictional payment method.",
    )
    return order
