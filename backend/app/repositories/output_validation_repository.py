"""Output/DLP/Action Validation repositories (AG-T069; ADR-0001's
`app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from app.domain.output_validation.models import ActionEffectRecord
from app.repositories.base import OrganizationScopedRepository


class ActionEffectRecordRepository(OrganizationScopedRepository[ActionEffectRecord]):
    model = ActionEffectRecord

    def list_for_token(self, execution_token_id: uuid.UUID) -> list[ActionEffectRecord]:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).execution_token_id == execution_token_id)
            .order_by(cast(Any, self.model).verified_at)
        )
        return list(self.session.execute(query).scalars().all())


__all__ = ["ActionEffectRecordRepository"]
