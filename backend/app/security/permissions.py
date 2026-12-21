"""RBAC permission matrix (AG-T007).

`Permission` is a coarse-grained category of action; this module answers "is
role X allowed to do category Y at all". This is deliberately separate from
(and earlier/coarser than) the policy-evaluation kernel (ADR-0003,
`app/policies/engine.py`), which makes content-level allow/block/redact
decisions for prompts, tool calls, and DLP — a role can be permitted to
*attempt* an approval or a policy edit at this layer while a specific
instance of that action is still denied by policy.

No explicit per-role permission table exists in the source spec beyond the
four role names and the five permission categories named in AG-T007's
evidence requirement ("read, policy edit, approval, connector admin and
action execution"), so the matrix below is a documented judgment call built
from the role descriptions already recorded for the demo Keycloak users
(deployments/keycloak/agentguard-dev-realm.json):

  - viewer:   read-only.
  - analyst:  investigates alerts/events; explicitly no policy edits or
              approvals.
  - approver: reviews and approves/denies high-risk actions, in addition
              to read access.
  - auditor:  reads the append-only audit trail and everything else
              readable; changes nothing. Separation of duties - an auditor
              must be able to review an admin's actions without being able
              to perform or alter them.
  - admin:    full administrative access, including connector/policy
              configuration and action-execution overrides.
  - organization_admin:
              admin plus the elevated cross-organization capability
              (spec §8.1), which is itself always audited.

Revisit this table once the real approval/execution workflow (AG-T070+)
defines finer-grained per-action authorization; it does not need to change
for that to happen, since call sites only ever ask for a `Permission`, never
enumerate roles themselves.
"""

from __future__ import annotations

from enum import StrEnum

from app.security.roles import ProjectRole


class Permission(StrEnum):
    READ = "read"
    POLICY_EDIT = "policy_edit"
    APPROVAL = "approval"
    CONNECTOR_ADMIN = "connector_admin"
    ACTION_EXECUTION = "action_execution"
    #: Read the append-only audit trail (spec §8.5). Separate from `READ`
    #: on purpose: the audit log records who did what across every module,
    #: so being able to read a registry is not by itself grounds to read the
    #: complete activity history of everyone in the organization.
    AUDIT_READ = "audit_read"
    #: Cross-organization administrative operations (spec §8.1: "explicit
    #: elevated role, reason, audit record and restricted interface").
    ORGANIZATION_ADMIN = "organization_admin"


_ROLE_PERMISSIONS: dict[ProjectRole, frozenset[Permission]] = {
    ProjectRole.VIEWER: frozenset({Permission.READ}),
    ProjectRole.ANALYST: frozenset({Permission.READ}),
    ProjectRole.APPROVER: frozenset({Permission.READ, Permission.APPROVAL}),
    # Auditor/Reviewer (spec §8.2): reads everything, changes nothing. The
    # only non-admin role holding AUDIT_READ.
    ProjectRole.AUDITOR: frozenset({Permission.READ, Permission.AUDIT_READ}),
    ProjectRole.ADMIN: frozenset(
        {
            Permission.READ,
            Permission.POLICY_EDIT,
            Permission.APPROVAL,
            Permission.CONNECTOR_ADMIN,
            Permission.ACTION_EXECUTION,
            Permission.AUDIT_READ,
        }
    ),
    # Organization Admin is Project Admin plus the elevated cross-
    # organization capability; it is a superset, never a sidegrade.
    ProjectRole.ORGANIZATION_ADMIN: frozenset(
        {
            Permission.READ,
            Permission.POLICY_EDIT,
            Permission.APPROVAL,
            Permission.CONNECTOR_ADMIN,
            Permission.ACTION_EXECUTION,
            Permission.AUDIT_READ,
            Permission.ORGANIZATION_ADMIN,
        }
    ),
}


def permissions_for_role(role: ProjectRole) -> frozenset[Permission]:
    return _ROLE_PERMISSIONS[role]


def permissions_for_roles(roles: frozenset[ProjectRole]) -> frozenset[Permission]:
    """A principal's effective permissions are the union across every role
    its token carries (a token may legitimately carry more than one)."""
    result: set[Permission] = set()
    for role in roles:
        result.update(_ROLE_PERMISSIONS[role])
    return frozenset(result)


def role_has_permission(role: ProjectRole, permission: Permission) -> bool:
    return permission in _ROLE_PERMISSIONS[role]


def principal_has_permission(roles: frozenset[ProjectRole], permission: Permission) -> bool:
    return permission in permissions_for_roles(roles)
