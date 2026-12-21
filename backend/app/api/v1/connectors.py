"""Connector administration API (spec §5.6, §2.4; ADR-0001: thin routers).

Exposes the connector framework's four read/diagnose operations over HTTP -
list what connectors exist and what each declares, validate a candidate
configuration, check health, and run a sync - so an operator can administer
connectors without a Python shell.

`execute_action` is deliberately **not** exposed. Every connector shipped in
this release declares `supports_actions: False`, and adding an HTTP path
that performs a real external side effect is exactly the thing §2.6 says
must go through policy, approval and verification first - not through a
generic connector passthrough.

Everything here is gated on `Permission.CONNECTOR_ADMIN` and audited as
`AuditAction.CONNECTOR_CHANGE` (§8.5 names "connector changes" explicitly).
Configuration echoes are scrubbed of anything secret-shaped before they are
audited or returned.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.connectors.base import (
    CapabilitySet,
    ConnectorContext,
    ConnectorError,
    ConnectorHealth,
    SyncResult,
    ValidationResult,
)
from app.connectors.registry import CONNECTOR_FACTORIES, build_connector
from app.core.db import get_db
from app.core.errors import ERROR_RESPONSES
from app.core.observability import current_correlation_id
from app.core.org_scope import OrganizationScope
from app.domain.audit.enums import AuditAction, AuditResult
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import audit_service

router = APIRouter(prefix="/connectors", tags=["connectors"])

DbDep = Annotated[Session, Depends(get_db)]
ConnectorAdminDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.CONNECTOR_ADMIN))
]


class ConnectorConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Reference into the secret store. The secret value itself is never
    #: accepted here - §5.6 forbids credentials travelling through the API.
    secret_ref: str | None = None
    settings: dict[str, object] = Field(default_factory=dict)


def _context(payload: ConnectorConfigRequest, context: OrganizationContextDep) -> ConnectorContext:
    return ConnectorContext(
        organization_id=str(context.organization_id),
        secret_ref=payload.secret_ref,
        settings=dict(payload.settings),
        correlation_id=current_correlation_id(),
    )


def _get(connector_id: str) -> object:
    try:
        return build_connector(connector_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"connector {connector_id!r} not found"
        ) from exc


@router.get("", response_model=list[str], responses=ERROR_RESPONSES)
def list_connectors(_principal: ConnectorAdminDep) -> list[str]:
    return sorted(CONNECTOR_FACTORIES)


@router.get("/{connector_id}/capabilities", response_model=CapabilitySet, responses=ERROR_RESPONSES)
def get_capabilities(
    connector_id: str, _principal: ConnectorAdminDep, context: OrganizationContextDep
) -> CapabilitySet:
    """§2.4's mandatory declaration for one connector - scope, permissions,
    rate limits, data classes, collection mode, checkpoint strategy,
    partial-failure behavior and revocation procedure."""
    connector = _get(connector_id)
    empty = ConnectorContext(organization_id=str(context.organization_id))
    return connector.capabilities(empty)  # type: ignore[attr-defined]


@router.post("/{connector_id}/validate", response_model=ValidationResult, responses=ERROR_RESPONSES)
def validate_connector_config(
    connector_id: str,
    payload: ConnectorConfigRequest,
    _principal: ConnectorAdminDep,
    context: OrganizationContextDep,
) -> ValidationResult:
    connector = _get(connector_id)
    return connector.validate_config(_context(payload, context))  # type: ignore[attr-defined]


@router.post("/{connector_id}/health", response_model=ConnectorHealth, responses=ERROR_RESPONSES)
def check_connector_health(
    connector_id: str,
    payload: ConnectorConfigRequest,
    _principal: ConnectorAdminDep,
    context: OrganizationContextDep,
) -> ConnectorHealth:
    connector = _get(connector_id)
    try:
        return connector.health(_context(payload, context))  # type: ignore[attr-defined]
    finally:
        connector.close()  # type: ignore[attr-defined]


@router.post("/{connector_id}/sync", response_model=SyncResult, responses=ERROR_RESPONSES)
def sync_connector(
    connector_id: str,
    payload: ConnectorConfigRequest,
    principal: ConnectorAdminDep,
    context: OrganizationContextDep,
    db: DbDep,
    checkpoint: str | None = None,
) -> SyncResult:
    """Run one sync and report its full outcome, including partial failure.

    A connector error is a 502, not a 500: the failure is in the upstream
    source, not in AgentGuard, and §9.4 requires a connector outage to
    degrade only that connector. Both outcomes are audited - a sync that
    failed is as interesting to an auditor as one that worked.
    """
    scope = OrganizationScope(context)
    connector = _get(connector_id)
    try:
        result: SyncResult = connector.sync(_context(payload, context), checkpoint)  # type: ignore[attr-defined]
    except ConnectorError as exc:
        audit_service.record_for_principal(
            db,
            scope,
            principal,
            action=AuditAction.CONNECTOR_CHANGE,
            target_type="connector",
            target_id=connector_id,
            result=AuditResult.FAILURE,
            reason="connector sync failed",
            change_summary={"code": exc.code},
        )
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=exc.message) from exc
    finally:
        connector.close()  # type: ignore[attr-defined]

    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.CONNECTOR_CHANGE,
        target_type="connector",
        target_id=connector_id,
        result=AuditResult.SUCCESS if not result.errors else AuditResult.FAILURE,
        reason="connector sync completed",
        change_summary={
            "processed_count": result.processed_count,
            "error_count": len(result.errors),
            "checkpoint": result.checkpoint,
        },
    )
    return result


__all__ = ["router"]
