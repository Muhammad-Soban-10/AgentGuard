"""Notifications/ticketing repositories (AG-T082; ADR-0001's
`app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from app.domain.notifications.enums import NotificationDeliveryStatus
from app.domain.notifications.models import NotificationDeliveryRecord, TicketLink
from app.repositories.base import OrganizationScopedRepository


class NotificationDeliveryRepository(OrganizationScopedRepository[NotificationDeliveryRecord]):
    model = NotificationDeliveryRecord

    def list_for_reference(
        self, reference_type: str, reference_id: uuid.UUID
    ) -> list[NotificationDeliveryRecord]:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).reference_type == reference_type)
            .where(cast(Any, self.model).reference_id == reference_id)
            .order_by(cast(Any, self.model).created_at)
        )
        return list(self.session.execute(query).scalars().all())

    def list_pending_for_retry(self, now: datetime) -> list[NotificationDeliveryRecord]:
        """Every `FAILED` delivery whose `next_attempt_at` has arrived -
        what `notification_service.retry_pending_deliveries` (standing in
        for a scheduled worker job, `workers/` having no database access
        wired yet per the same documented gap `ExportStatus`'s docstring
        already names) re-attempts."""
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).status == NotificationDeliveryStatus.FAILED.value)
            .where(cast(Any, self.model).next_attempt_at <= now)
            .order_by(cast(Any, self.model).next_attempt_at)
        )
        return list(self.session.execute(query).scalars().all())


class TicketLinkRepository(OrganizationScopedRepository[TicketLink]):
    model = TicketLink

    def get_for_incident(self, incident_id: uuid.UUID) -> TicketLink | None:
        query = self.scope.query(self.model).where(cast(Any, self.model).incident_id == incident_id)
        return self.session.execute(query).scalars().first()


__all__ = ["NotificationDeliveryRepository", "TicketLinkRepository"]
