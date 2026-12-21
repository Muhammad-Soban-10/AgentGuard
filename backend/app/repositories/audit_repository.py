"""Audit trail repository (spec §8.5; ADR-0001's
`app/repositories/<module>_repository.py`).

Deliberately narrower than `OrganizationScopedRepository`'s full surface:
`save()` exists on the base class for mutable entities, but an audit record
is never updated, so this repository exposes append and read paths only. The
model's own SQLAlchemy `before_update`/`before_delete` guards are the
enforcement; leaving `save()` off the intended API is the signpost.
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from sqlalchemy import Select

from app.core.pagination import PageParams, paginate
from app.domain.audit.models import AuditRecord
from app.repositories.base import OrganizationScopedRepository


class AuditRecordRepository(OrganizationScopedRepository[AuditRecord]):
    model = AuditRecord

    def _filtered_query(
        self,
        *,
        action: str | None = None,
        result: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        correlation_id: str | None = None,
    ) -> Select[Any]:
        query = self.scope.query(self.model)
        model = cast(Any, self.model)
        if action is not None:
            query = query.where(model.action == action)
        if result is not None:
            query = query.where(model.result == result)
        if target_type is not None:
            query = query.where(model.target_type == target_type)
        if target_id is not None:
            query = query.where(model.target_id == target_id)
        if correlation_id is not None:
            query = query.where(model.correlation_id == correlation_id)
        return query

    def page_filtered(
        self,
        params: PageParams,
        *,
        action: str | None = None,
        result: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        correlation_id: str | None = None,
    ) -> tuple[list[AuditRecord], int]:
        """One organization-scoped, optionally filtered page of audit records.

        Every filter is an equality match on an indexed column against a
        controlled vocabulary or an identifier - none of them is free-text
        search, so this cannot become an unindexed scan over a table that
        only ever grows.
        """
        query = self._filtered_query(
            action=action,
            result=result,
            target_type=target_type,
            target_id=target_id,
            correlation_id=correlation_id,
        )
        rows, total = paginate(self.session, query, self.model, params)
        return cast(list[AuditRecord], rows), total

    def list_for_target(self, target_type: str, target_id: uuid.UUID | str) -> list[AuditRecord]:
        query = self._filtered_query(target_type=target_type, target_id=str(target_id)).order_by(
            cast(Any, self.model).created_at
        )
        return list(self.session.execute(query).scalars().all())


__all__ = ["AuditRecordRepository"]
