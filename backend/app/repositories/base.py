"""Generic organization-scoped repository base (AG-T005).

Per-module repositories (`backend/app/repositories/<module>_repository.py`,
per ADR-0001) should subclass this rather than querying the session directly,
so organization scoping is structural — enforced by the base class — instead
of something each repository has to remember to apply correctly.
"""

from __future__ import annotations

from typing import Any, cast

from sqlalchemy.orm import Session

from app.core.db import Base
from app.core.org_scope import OrganizationScope
from app.core.pagination import PageParams, paginate


class OrganizationScopedRepository[ModelT: Base]:
    """CRUD helpers that always filter/stamp by the repository's own
    `OrganizationScope`. A row that belongs to a different organization is
    treated as not found, never as a permission error that would confirm its
    existence to a caller outside that organization."""

    model: type[ModelT]

    def __init__(self, session: Session, scope: OrganizationScope) -> None:
        self.session = session
        self.scope = scope

    def add(self, instance: ModelT) -> ModelT:
        self.scope.stamp(instance)
        self.session.add(instance)
        self.session.flush()
        return instance

    def get(self, entity_id: object) -> ModelT | None:
        row = self.session.get(self.model, entity_id)
        if row is None:
            return None
        # ModelT is only bound to Base; callers are expected to only use this
        # base class with organization-owned models, same caveat as query()/
        # stamp() in org_scope.py.
        if cast(Any, row).organization_id != self.scope.organization_id:
            return None
        return row

    def list_all(self) -> list[ModelT]:
        return list(self.session.execute(self.scope.query(self.model)).scalars().all())

    def list_page(self, params: PageParams) -> tuple[list[ModelT], int]:
        """One organization-scoped page plus the total matching count (spec
        §5.4). The scope filter is applied by `self.scope.query()` exactly as
        it is for `list_all()`; `paginate()` only orders, slices and counts
        what it is handed, so pagination can never widen the scope."""
        rows, total = paginate(self.session, self.scope.query(self.model), self.model, params)
        return cast(list[ModelT], rows), total

    def save(self, instance: ModelT) -> ModelT:
        """Persist changes made to an already-tracked instance (e.g. one
        returned by `get()` and then mutated by a caller). Does not re-stamp
        `organization_id` - only `add()` does that, since an existing row's
        organization must never change."""
        self.session.add(instance)
        self.session.flush()
        return instance

    def get_by_source_record_id(self, source_record_id: str) -> ModelT | None:
        """Find the (at most one, per AG-T020 import dedup) row in this
        organization with the given `source_record_id` - the mechanism a
        generic import (AG-T020) uses to decide "update this existing row"
        vs. "create a new one" for a re-imported external record, so
        re-running the same import is idempotent rather than duplicating."""
        query = self.scope.query(self.model).where(
            cast(Any, self.model).source_record_id == source_record_id
        )
        return self.session.execute(query).scalars().first()
