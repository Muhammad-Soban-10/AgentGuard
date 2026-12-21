"""Canonical project roles and OIDC realm-role mapping (AG-T006, spec §8.2).

The project roles below are what AG-T007's authorization layer checks
against — never the raw OIDC realm role names directly, so a Keycloak role
rename or a future switch to a different OIDC provider only touches
`_REALM_ROLE_MAP`, not every call site.

Spec §8.2 names six minimum roles: "Organization Admin, Project Admin,
Analyst/Engineer, Operator/Responder, Auditor/Reviewer and Read Only". They
map onto this enum as:

| Spec role            | `ProjectRole`         |
|----------------------|-----------------------|
| Organization Admin   | `ORGANIZATION_ADMIN`  |
| Project Admin        | `ADMIN`               |
| Analyst/Engineer     | `ANALYST`             |
| Operator/Responder   | `APPROVER`            |
| Auditor/Reviewer     | `AUDITOR`             |
| Read Only            | `VIEWER`              |

`APPROVER` keeps its existing name rather than being renamed to `operator`:
it is the role that approves/denies high-risk actions, which is exactly the
Operator/Responder responsibility, and the name is already baked into the
demo realm, every `require_permission` test and the approval UI. Renaming it
would be a breaking identity change for no behavioural gain.

`AUDITOR` is a genuinely new, deliberately *narrow* role: it is the only
non-admin role that can read the append-only audit trail (§8.5), and it can
do nothing else that changes state - which is the separation of duties an
auditor role exists to provide.
"""

from __future__ import annotations

from enum import StrEnum


class ProjectRole(StrEnum):
    VIEWER = "viewer"
    ANALYST = "analyst"
    APPROVER = "approver"
    AUDITOR = "auditor"
    ADMIN = "admin"
    ORGANIZATION_ADMIN = "organization_admin"


# OIDC realm role name -> canonical ProjectRole. Deliberately an explicit table
# rather than a bare `ProjectRole(name)` coercion, so the two naming schemes
# are free to diverge later.
_REALM_ROLE_MAP: dict[str, ProjectRole] = {
    "viewer": ProjectRole.VIEWER,
    "analyst": ProjectRole.ANALYST,
    "approver": ProjectRole.APPROVER,
    "auditor": ProjectRole.AUDITOR,
    "admin": ProjectRole.ADMIN,
    "organization_admin": ProjectRole.ORGANIZATION_ADMIN,
}


def map_realm_roles_to_project_roles(realm_roles: list[str]) -> frozenset[ProjectRole]:
    """Map OIDC realm role names to canonical `ProjectRole`s.

    Unrecognized realm role names (e.g. Keycloak's own default
    `offline_access`, `uma_authorization`) are silently dropped rather than
    raising — a token may legitimately carry roles AgentGuard does not (yet)
    recognize, and that alone is not a validation failure.
    """
    return frozenset(_REALM_ROLE_MAP[name] for name in realm_roles if name in _REALM_ROLE_MAP)
