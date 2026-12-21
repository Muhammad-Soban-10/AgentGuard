"""AG-T005: organization-scope unit tests (positive and negative)."""

from __future__ import annotations

import uuid

import pytest

from app.core.models import Workspace
from app.core.org_scope import (
    OrganizationContext,
    OrganizationScope,
    OrganizationScopeError,
    resolve_context_from_event,
    resolve_context_from_headers,
    resolve_context_from_job_kwargs,
)

ORG_A = uuid.uuid4()
ORG_B = uuid.uuid4()


class _NotOrganizationOwned:
    """A stand-in for a model with no organization_id column."""


def _scope(org: uuid.UUID) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=org))


def test_query_filters_to_the_scoped_organization() -> None:
    compiled = str(_scope(ORG_A).query(Workspace))
    assert "organization_id" in compiled


def test_query_rejects_a_model_without_organization_id() -> None:
    with pytest.raises(OrganizationScopeError):
        _scope(ORG_A).query(_NotOrganizationOwned)  # type: ignore[type-var]


def test_stamp_sets_organization_id_from_the_scope_not_the_caller() -> None:
    workspace = Workspace(organization_id=ORG_B, name="x", slug="x")
    _scope(ORG_A).stamp(workspace)
    assert workspace.organization_id == ORG_A


def test_stamp_rejects_an_instance_without_organization_id() -> None:
    with pytest.raises(OrganizationScopeError):
        _scope(ORG_A).stamp(_NotOrganizationOwned())  # type: ignore[type-var]


def test_cache_key_is_prefixed_and_distinct_per_organization() -> None:
    key_a = _scope(ORG_A).cache_key("registry", "assets")
    key_b = _scope(ORG_B).cache_key("registry", "assets")
    assert key_a != key_b
    assert key_a.startswith(f"org:{ORG_A}:")


def test_cache_key_requires_at_least_one_part() -> None:
    with pytest.raises(OrganizationScopeError):
        _scope(ORG_A).cache_key()


def test_object_path_is_prefixed_and_distinct_per_organization() -> None:
    path_a = _scope(ORG_A).object_path("evidence", "e1.json")
    path_b = _scope(ORG_B).object_path("evidence", "e1.json")
    assert path_a != path_b
    assert path_a.startswith(f"{ORG_A}/")


def test_object_path_requires_at_least_one_part() -> None:
    with pytest.raises(OrganizationScopeError):
        _scope(ORG_A).object_path()


def test_resolve_context_from_headers_valid() -> None:
    ctx = resolve_context_from_headers(str(ORG_A))
    assert ctx.organization_id == ORG_A
    assert ctx.workspace_id is None


def test_resolve_context_from_headers_with_workspace() -> None:
    workspace_id = uuid.uuid4()
    ctx = resolve_context_from_headers(str(ORG_A), str(workspace_id))
    assert ctx.workspace_id == workspace_id


@pytest.mark.parametrize("bad_org", [None, "", "not-a-uuid"])
def test_resolve_context_from_headers_rejects_invalid_organization_id(
    bad_org: str | None,
) -> None:
    with pytest.raises(OrganizationScopeError):
        resolve_context_from_headers(bad_org)


def test_resolve_context_from_headers_rejects_invalid_workspace_id() -> None:
    with pytest.raises(OrganizationScopeError):
        resolve_context_from_headers(str(ORG_A), "not-a-uuid")


def test_resolve_context_from_job_kwargs_valid() -> None:
    ctx = resolve_context_from_job_kwargs({"organization_id": str(ORG_A)})
    assert ctx.organization_id == ORG_A


def test_resolve_context_from_job_kwargs_missing_organization_id() -> None:
    with pytest.raises(OrganizationScopeError):
        resolve_context_from_job_kwargs({})


def test_resolve_context_from_job_kwargs_rejects_non_string_organization_id() -> None:
    with pytest.raises(OrganizationScopeError):
        resolve_context_from_job_kwargs({"organization_id": 123})


def test_resolve_context_from_event_valid() -> None:
    ctx = resolve_context_from_event({"organization_id": str(ORG_A), "workspace_id": None})
    assert ctx.organization_id == ORG_A


def test_resolve_context_from_event_missing_organization_id() -> None:
    with pytest.raises(OrganizationScopeError):
        resolve_context_from_event({"payload": {}})
