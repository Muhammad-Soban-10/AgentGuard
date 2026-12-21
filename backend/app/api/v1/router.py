from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import CurrentPrincipalDep
from app.api.v1.agent_sessions import router as agent_sessions_router
from app.api.v1.approval import router as approval_router
from app.api.v1.audit import router as audit_router
from app.api.v1.connectors import router as connectors_router
from app.api.v1.investigation import router as investigation_router
from app.api.v1.knowledge import router as knowledge_router
from app.api.v1.memory_security import router as memory_security_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.organization_admin import router as organization_admin_router
from app.api.v1.policy_admin import router as policy_admin_router
from app.api.v1.prompt_rag_inspection import router as prompt_rag_inspection_router
from app.api.v1.registry import router as registry_router
from app.api.v1.registry_graph import router as registry_graph_router
from app.api.v1.registry_import import router as registry_import_router
from app.api.v1.registry_sdk import router as registry_sdk_router
from app.api.v1.support_demo import router as support_demo_router
from app.api.v1.tool_authorization import router as tool_authorization_router
from app.api.v1.traces import router as traces_router
from app.core.config import settings
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.security.principal import AuthenticatedPrincipal

router = APIRouter()
router.include_router(knowledge_router)
router.include_router(support_demo_router)
router.include_router(registry_router)
router.include_router(registry_graph_router)
router.include_router(registry_import_router)
router.include_router(registry_sdk_router)
router.include_router(prompt_rag_inspection_router)
router.include_router(tool_authorization_router)
router.include_router(approval_router)
router.include_router(investigation_router)
router.include_router(organization_admin_router)
router.include_router(policy_admin_router)
router.include_router(notifications_router)
router.include_router(audit_router)
router.include_router(agent_sessions_router)
router.include_router(memory_security_router)
router.include_router(traces_router)
router.include_router(connectors_router)


@router.get("/system/info", tags=["system"])
async def system_info() -> dict[str, object]:
    """Non-secret runtime facts the UI uses to render accurately: the
    release version, and the resolved feature-flag set (NFR-012) so the
    frontend never has to guess whether an optional capability is on."""
    return {
        "project": "AgentGuard",
        "api_version": "v1",
        "version": settings.app_version,
        "environment": settings.app_env,
        "high_risk_actions_enabled": settings.high_risk_actions_enabled,
        "sandbox_actions_enabled": settings.sandbox_actions_enabled,
        "fail_closed_high_risk": settings.fail_closed_high_risk,
        "feature_flags": settings.feature_flags,
        "hidden_chain_of_thought_collection": False,
    }


@router.get("/whoami", tags=["auth"])
async def whoami(principal: CurrentPrincipalDep) -> dict[str, object]:
    """Demonstrates AG-T006's OIDC wiring end-to-end: requires a valid bearer
    token and returns the resolved identity, organization, and mapped
    project roles. Role-based *authorization* (what each role may do) is
    AG-T007's layer, not this endpoint's."""
    return {
        "subject": principal.subject,
        "email": principal.email,
        "organization_id": str(principal.organization_id),
        "roles": sorted(role.value for role in principal.roles),
    }


def _permission_check_endpoint(permission: Permission) -> dict[str, str]:
    return {"permission": permission.value, "result": "allowed"}


# Demonstrates AG-T007's central permission checks end-to-end, one per
# permission category named in its evidence requirement. Each per-module
# resource endpoint added from AG-T011 onward applies `require_permission`
# the same way; these are intentionally minimal scaffolding, not real
# business endpoints, and are expected to be superseded by the real ones.
@router.get("/rbac-demo/read", tags=["rbac-demo"])
async def rbac_demo_read(
    _principal: Annotated[AuthenticatedPrincipal, Depends(require_permission(Permission.READ))],
) -> dict[str, str]:
    return _permission_check_endpoint(Permission.READ)


@router.post("/rbac-demo/policy-edit", tags=["rbac-demo"])
async def rbac_demo_policy_edit(
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permission(Permission.POLICY_EDIT))
    ],
) -> dict[str, str]:
    return _permission_check_endpoint(Permission.POLICY_EDIT)


@router.post("/rbac-demo/approval", tags=["rbac-demo"])
async def rbac_demo_approval(
    _principal: Annotated[AuthenticatedPrincipal, Depends(require_permission(Permission.APPROVAL))],
) -> dict[str, str]:
    return _permission_check_endpoint(Permission.APPROVAL)


@router.post("/rbac-demo/connector-admin", tags=["rbac-demo"])
async def rbac_demo_connector_admin(
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permission(Permission.CONNECTOR_ADMIN))
    ],
) -> dict[str, str]:
    return _permission_check_endpoint(Permission.CONNECTOR_ADMIN)


@router.post("/rbac-demo/action-execution", tags=["rbac-demo"])
async def rbac_demo_action_execution(
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permission(Permission.ACTION_EXECUTION))
    ],
) -> dict[str, str]:
    return _permission_check_endpoint(Permission.ACTION_EXECUTION)


@router.get("/rbac-demo/audit-read", tags=["rbac-demo"])
async def rbac_demo_audit_read(
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permission(Permission.AUDIT_READ))
    ],
) -> dict[str, str]:
    return _permission_check_endpoint(Permission.AUDIT_READ)


@router.post("/rbac-demo/organization-admin", tags=["rbac-demo"])
async def rbac_demo_organization_admin(
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permission(Permission.ORGANIZATION_ADMIN))
    ],
) -> dict[str, str]:
    return _permission_check_endpoint(Permission.ORGANIZATION_ADMIN)
