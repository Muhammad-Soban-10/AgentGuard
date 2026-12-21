"""AG-T005: organization isolation tests for the repository base
(positive: same-organization access works; negative: cross-organization
access never leaks a row)."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.models import Workspace
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.repositories.base import OrganizationScopedRepository

ORG_A = uuid.uuid4()
ORG_B = uuid.uuid4()


class WorkspaceRepository(OrganizationScopedRepository[Workspace]):
    model = Workspace


def _repo(session: Session, organization_id: uuid.UUID) -> WorkspaceRepository:
    return WorkspaceRepository(session, OrganizationScope(OrganizationContext(organization_id)))


def test_created_row_is_visible_within_its_own_organization(sqlite_session: Session) -> None:
    repo_a = _repo(sqlite_session, ORG_A)
    created = repo_a.add(Workspace(name="Alpha", slug="alpha"))
    sqlite_session.commit()

    fetched = repo_a.get(created.id)
    assert fetched is not None
    assert fetched.name == "Alpha"


def test_row_created_under_one_organization_is_invisible_to_another(
    sqlite_session: Session,
) -> None:
    repo_a = _repo(sqlite_session, ORG_A)
    repo_b = _repo(sqlite_session, ORG_B)

    created = repo_a.add(Workspace(name="Alpha", slug="alpha"))
    sqlite_session.commit()

    assert repo_b.get(created.id) is None


def test_add_stamps_organization_id_from_repository_scope_even_if_unset(
    sqlite_session: Session,
) -> None:
    repo_a = _repo(sqlite_session, ORG_A)
    workspace = Workspace(name="Alpha", slug="alpha")  # organization_id intentionally unset

    created = repo_a.add(workspace)

    assert created.organization_id == ORG_A


def test_add_ignores_a_caller_supplied_organization_id_from_a_different_org(
    sqlite_session: Session,
) -> None:
    repo_a = _repo(sqlite_session, ORG_A)
    # A caller mistakenly (or maliciously) sets the wrong organization_id up front.
    workspace = Workspace(organization_id=ORG_B, name="Alpha", slug="alpha")

    created = repo_a.add(workspace)

    assert created.organization_id == ORG_A


def test_list_all_only_returns_rows_for_the_scoped_organization(sqlite_session: Session) -> None:
    repo_a = _repo(sqlite_session, ORG_A)
    repo_b = _repo(sqlite_session, ORG_B)

    repo_a.add(Workspace(name="Alpha-1", slug="alpha-1"))
    repo_a.add(Workspace(name="Alpha-2", slug="alpha-2"))
    repo_b.add(Workspace(name="Beta-1", slug="beta-1"))
    sqlite_session.commit()

    names_a = {w.name for w in repo_a.list_all()}
    names_b = {w.name for w in repo_b.list_all()}

    assert names_a == {"Alpha-1", "Alpha-2"}
    assert names_b == {"Beta-1"}
