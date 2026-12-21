"""AG-T006: OIDC realm-role to ProjectRole mapping."""

from __future__ import annotations

import pytest

from app.security.roles import ProjectRole, map_realm_roles_to_project_roles


@pytest.mark.parametrize(
    ("realm_role", "expected"),
    [
        ("viewer", ProjectRole.VIEWER),
        ("analyst", ProjectRole.ANALYST),
        ("approver", ProjectRole.APPROVER),
        ("admin", ProjectRole.ADMIN),
    ],
)
def test_each_known_realm_role_maps_to_its_project_role(
    realm_role: str, expected: ProjectRole
) -> None:
    assert map_realm_roles_to_project_roles([realm_role]) == {expected}


def test_unknown_realm_roles_are_dropped_not_raised() -> None:
    # Keycloak assigns these to every user by default; they must not surface
    # as (or block resolution of) a ProjectRole.
    mapped = map_realm_roles_to_project_roles(["offline_access", "uma_authorization", "admin"])
    assert mapped == {ProjectRole.ADMIN}


def test_empty_role_list_maps_to_empty_set() -> None:
    assert map_realm_roles_to_project_roles([]) == frozenset()


def test_multiple_known_roles_all_map() -> None:
    mapped = map_realm_roles_to_project_roles(["viewer", "analyst"])
    assert mapped == {ProjectRole.VIEWER, ProjectRole.ANALYST}
