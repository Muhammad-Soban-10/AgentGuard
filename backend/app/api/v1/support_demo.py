"""Local-only support desk demonstration. Its ledger holds fictional orders."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, text

from app.api.deps import OrganizationContextDep
from app.api.v1.approval import ApprovalPrincipalDep, DbDep, ReadPrincipalDep
from app.core.config import settings
from app.core.org_scope import OrganizationScope
from app.domain.support_order import SupportOrder
from app.services import approval_service, support_demo


def local_demo() -> None:
    if not settings.support_demo_enabled:
        raise HTTPException(404, "Local demo is disabled")


router = APIRouter(
    prefix="/support-demo", tags=["local support agent"], dependencies=[Depends(local_demo)]
)


class OrderView(BaseModel):
    id: UUID
    session_id: UUID
    approval_id: UUID | None
    created_at: datetime
    amount_cents: int
    refunded_cents: int
    destination: str
    status: str
    decisions: list[dict[str, str]]


def view(db: DbDep, scope: OrganizationScope, order: SupportOrder) -> OrderView:
    approval = (
        approval_service.get_approval_request(db, scope, order.approval_id)
        if order.approval_id
        else None
    )
    return OrderView.model_validate(
        {
            **order.__dict__,
            "status": "credited"
            if order.refunded_cents
            else approval.status
            if approval
            else "closed",
        }
    )


@router.get("")
def orders(
    db: DbDep, context: OrganizationContextDep, principal: ReadPrincipalDep
) -> list[OrderView]:
    scope = OrganizationScope(context)
    rows = db.scalars(
        select(SupportOrder)
        .where(SupportOrder.organization_id == scope.organization_id)
        .order_by(SupportOrder.created_at.desc())
        .limit(10)
    )
    return [view(db, scope, row) for row in rows]


@router.put("/{order_id}")
def start(
    order_id: UUID, db: DbDep, context: OrganizationContextDep, principal: ApprovalPrincipalDep
) -> OrderView:
    scope = OrganizationScope(context)
    # Serialize first-time tool provisioning and retries for this organization's demo.
    db.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": scope.organization_id.int % (2**63)}
    )
    order = db.get(SupportOrder, order_id)
    if order and order.organization_id != scope.organization_id:
        raise HTTPException(404, "Order not found")
    if order is None:
        support_demo.register(db, scope)
        order = support_demo.run_agent(db, scope, order_id)
    return view(db, scope, order)


@router.post("/{order_id}/settle")
def settle(
    order_id: UUID, db: DbDep, context: OrganizationContextDep, principal: ApprovalPrincipalDep
) -> OrderView:
    scope = OrganizationScope(context)
    try:
        return view(db, scope, support_demo.settle(db, scope, order_id))
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
