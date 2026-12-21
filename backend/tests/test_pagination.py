"""Spec §5.4 evidence: organization-safe pagination with stable ordering.

Two properties matter more than "a limit is applied", and both are tested
here against real rows in a real database session:

- **Stability.** Offset paging over a non-unique sort key silently skips or
  repeats rows between pages. `apply_ordering` appends the primary key as a
  tiebreaker; the test that proves it creates many rows sharing one
  `created_at` and asserts that walking every page yields each row exactly
  once.
- **Scope.** The page envelope's `total` is counted under the caller's
  organization scope, not globally - an accurate-but-global count would
  disclose another organization's row volume even with its rows filtered
  out of `items`.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.core.pagination import DEFAULT_LIMIT, MAX_LIMIT, PageParams, build_page
from app.domain.registry.enums import Environment
from app.domain.registry.models import AISystem
from app.main import app
from app.repositories.registry_repository import AISystemRepository

ORG_ID = "11111111-1111-4111-8111-111111111111"
OTHER_ORG_ID = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def client(sqlite_session: Session) -> Generator[TestClient, None, None]:
    def _get_db_override() -> Generator[Session, None, None]:
        try:
            yield sqlite_session
        except Exception:
            sqlite_session.rollback()
            raise

    app.dependency_overrides[get_db] = _get_db_override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def _headers(issue_token: Callable[..., str], organization_id: str = ORG_ID) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {issue_token(roles=['admin'], organization_id=organization_id)}"
    }


def _seed(session: Session, organization_id: str, count: int, *, prefix: str) -> None:
    """Insert `count` rows that deliberately share one `created_at`, so the
    only thing making their order deterministic is the primary-key
    tiebreaker."""
    scope = OrganizationScope(OrganizationContext(uuid.UUID(organization_id)))
    repo = AISystemRepository(session, scope)
    frozen = datetime(2026, 1, 1, tzinfo=UTC)
    for index in range(count):
        row = AISystem(
            name=f"{prefix}-{index:03d}",
            purpose="p",
            environment=Environment.PRODUCTION.value,
            owner="a@example.test",
        )
        row.created_at = frozen
        repo.add(row)
    session.flush()


def test_build_page_reports_next_offset_until_the_last_page() -> None:
    params = PageParams(limit=2, offset=0)
    page = build_page(["a", "b"], total=5, params=params)
    assert page.next_offset == 2

    last = build_page(["e"], total=5, params=PageParams(limit=2, offset=4))
    assert last.next_offset is None


def test_walking_every_page_yields_each_row_exactly_once(
    client: TestClient, issue_token: Callable[..., str], sqlite_session: Session
) -> None:
    _seed(sqlite_session, ORG_ID, 25, prefix="stable")

    seen: list[str] = []
    offset = 0
    while True:
        body = client.get(
            f"/api/v1/registry/ai-systems?limit=4&offset={offset}",
            headers=_headers(issue_token),
        ).json()
        seen.extend(row["id"] for row in body["items"])
        if body["next_offset"] is None:
            break
        offset = body["next_offset"]

    assert len(seen) == 25
    assert len(set(seen)) == 25, "offset paging repeated or skipped a row"


def test_total_is_counted_under_the_callers_organization_scope(
    client: TestClient, issue_token: Callable[..., str], sqlite_session: Session
) -> None:
    _seed(sqlite_session, ORG_ID, 3, prefix="mine")
    _seed(sqlite_session, OTHER_ORG_ID, 7, prefix="theirs")

    body = client.get("/api/v1/registry/ai-systems?limit=2", headers=_headers(issue_token)).json()

    assert body["total"] == 3, "total leaked another organization's rows"
    assert len(body["items"]) == 2
    assert all(row["name"].startswith("mine-") for row in body["items"])


def test_sorting_ascending_and_descending_are_exact_reverses(
    client: TestClient, issue_token: Callable[..., str], sqlite_session: Session
) -> None:
    _seed(sqlite_session, ORG_ID, 5, prefix="sorted")

    ascending = client.get(
        "/api/v1/registry/ai-systems?sort=name&order=asc&limit=100", headers=_headers(issue_token)
    ).json()["items"]
    descending = client.get(
        "/api/v1/registry/ai-systems?sort=name&order=desc&limit=100", headers=_headers(issue_token)
    ).json()["items"]

    assert [row["name"] for row in ascending] == sorted(row["name"] for row in ascending)
    assert [row["name"] for row in ascending] == [row["name"] for row in reversed(descending)]


def test_an_unknown_sort_column_is_a_422_not_a_500(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """`sort` is attacker-controlled input reaching the query builder. It
    must be rejected against the mapped model's real columns, with the
    allowed set named, rather than interpolated or crashing."""
    response = client.get(
        "/api/v1/registry/ai-systems?sort=name); DROP TABLE ai_systems;--",
        headers=_headers(issue_token),
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["field"] == "sort"
    assert "expected one of" in error["details"][0]["reason"]


def test_limit_is_bounded_so_a_caller_cannot_request_an_unbounded_page(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    over = client.get(
        f"/api/v1/registry/ai-systems?limit={MAX_LIMIT + 1}", headers=_headers(issue_token)
    )
    assert over.status_code == 422

    at_max = client.get(
        f"/api/v1/registry/ai-systems?limit={MAX_LIMIT}", headers=_headers(issue_token)
    )
    assert at_max.status_code == 200


def test_negative_offset_is_rejected(client: TestClient, issue_token: Callable[..., str]) -> None:
    assert (
        client.get(
            "/api/v1/registry/ai-systems?offset=-1", headers=_headers(issue_token)
        ).status_code
        == 422
    )


def test_default_limit_is_applied_when_none_is_requested(
    client: TestClient, issue_token: Callable[..., str], sqlite_session: Session
) -> None:
    _seed(sqlite_session, ORG_ID, DEFAULT_LIMIT + 10, prefix="defaulted")

    body = client.get("/api/v1/registry/ai-systems", headers=_headers(issue_token)).json()

    assert body["limit"] == DEFAULT_LIMIT
    assert len(body["items"]) == DEFAULT_LIMIT
    assert body["total"] == DEFAULT_LIMIT + 10
    assert body["next_offset"] == DEFAULT_LIMIT
