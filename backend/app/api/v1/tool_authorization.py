"""Tool authorization / action firewall API routes (AG-T060; ADR-0001:
routers stay thin, one service-method call per endpoint).

Permission mapping mirrors `registry.py`'s own documented judgment call:
`Permission.READ` for the read-only `evaluate` endpoint (it performs no
writes - the caller's tool-call attempt is transient input, not a stored
resource, the same reasoning AG-T045's `prompt_rag_inspection.py` already
used), `Permission.CONNECTOR_ADMIN` for `risk-profiles` and `change-alert`
(both persist new rows - a risk profile, a fingerprint observation, and
possibly a trust-state change).

`evaluate` deliberately does not accept a caller-supplied `side_effect_class`
- it looks the tool up by `tool_registry_entry_id` in the tool registry
(AG-T018) and uses the value already recorded there, so a caller cannot
misrepresent a tool's own declared side-effect class to influence its
policy decision. `change-alert` similarly resolves the owning MCP server
from the registry (AG-T017) when `mcp_server_id` is given, rather than
trusting a caller-supplied entity."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.core.db import get_db
from app.core.org_scope import OrganizationScope
from app.domain.registry.enums import SideEffectClass
from app.domain.tool_authorization.models import ToolRiskProfile
from app.schemas.tool_authorization import (
    RiskProfileCreateRequest,
    ToolAuthorizationEvaluateRequest,
    ToolChangeAlertRequest,
    ToolRiskProfileRead,
)
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import registry_service
from app.services.mcp_trust_service import ToolChangeAlert, evaluate_tool_change_alert
from app.services.tool_authorization_service import (
    ToolAuthorizationOutcome,
    authorize_tool_action,
    create_risk_profile,
)

router = APIRouter(prefix="/tool-authorization", tags=["tool-authorization"])

DbDep = Annotated[Session, Depends(get_db)]
ReadPrincipalDep = Annotated[CurrentPrincipalDep, Depends(require_permission(Permission.READ))]
WritePrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.CONNECTOR_ADMIN))
]


@router.post(
    "/risk-profiles", response_model=ToolRiskProfileRead, status_code=status.HTTP_201_CREATED
)
def create_tool_risk_profile(
    payload: RiskProfileCreateRequest,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ToolRiskProfile:
    return create_risk_profile(
        db,
        OrganizationScope(context),
        tool_registry_entry_id=payload.tool_registry_entry_id,
        target_class=payload.target_class,
        data_classes_accessed=[value.value for value in payload.data_classes_accessed],
        reversible=payload.reversible,
        default_obligations=[value.value for value in payload.default_obligations],
    )


@router.post("/change-alert", response_model=ToolChangeAlert)
def evaluate_change_alert(
    payload: ToolChangeAlertRequest,
    principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ToolChangeAlert:
    scope = OrganizationScope(context)
    mcp_server = None
    if payload.mcp_server_id is not None:
        mcp_server = registry_service.get_mcp_server_registry_entry(
            db, scope, payload.mcp_server_id
        )
        if mcp_server is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"mcp_server_registry_entry {payload.mcp_server_id} not found",
            )
    return evaluate_tool_change_alert(
        db,
        scope,
        tool_registry_entry_id=payload.tool_registry_entry_id,
        schema=payload.schema_,
        description=payload.description,
        mcp_server=mcp_server,
        changed_by=principal.subject,
    )


@router.post("/evaluate", response_model=ToolAuthorizationOutcome)
def evaluate(
    payload: ToolAuthorizationEvaluateRequest,
    principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ToolAuthorizationOutcome:
    scope = OrganizationScope(context)
    tool = registry_service.get_tool_registry_entry(db, scope, payload.tool_registry_entry_id)
    if tool is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"tool_registry_entry {payload.tool_registry_entry_id} not found",
        )
    return authorize_tool_action(
        db,
        scope,
        correlation_id=payload.correlation_id,
        subject=payload.subject,
        agent_id=payload.agent_id,
        session_id=payload.session_id,
        tool_registry_entry_id=payload.tool_registry_entry_id,
        target=payload.target,
        arguments=payload.arguments,
        side_effect_class=SideEffectClass(tool.side_effect_class),
        delegation_grant_id=payload.delegation_grant_id,
        data_classes=[value.value for value in payload.data_classes],
    )


__all__ = ["router"]
