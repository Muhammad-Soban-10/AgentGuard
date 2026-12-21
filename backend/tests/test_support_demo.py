from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.object_storage import _expired_evidence
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.schemas.investigation import ExportJobRead
from app.services import support_demo


def test_support_order_cannot_be_settled_from_another_organization(sqlite_session: Session):
    scope = OrganizationScope(OrganizationContext(uuid4()))
    support_demo.register(sqlite_session, scope)
    order = support_demo.run_agent(sqlite_session, scope)
    other = OrganizationScope(OrganizationContext(uuid4()))
    with pytest.raises(LookupError):
        support_demo.settle(sqlite_session, other, order.id)
    assert order.refunded_cents == 0


def test_retention_preserves_export_metadata_and_hides_expired_content():
    now = datetime.now(UTC)
    old = now - timedelta(hours=settings.export_retention_hours, seconds=1)
    view = ExportJobRead(
        id=uuid4(),
        organization_id=uuid4(),
        created_at=old,
        finished_at=old,
        export_type="findings",
        format="json",
        status="completed",
        requested_by="test",
        content="fictional proof",
        content_encoding="plain",
        reference_id=None,
        manifest=None,
        error=None,
        started_at=old,
    )
    assert view.content is None and view.finished_at == old
    key = f"{uuid4()}/evidence/sample"
    assert _expired_evidence(key, now - timedelta(days=settings.evidence_retention_days, seconds=1))
    assert not _expired_evidence(key, now)
