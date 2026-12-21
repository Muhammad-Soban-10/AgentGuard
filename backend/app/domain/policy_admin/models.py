"""Policy administration entities (AG-T081; spec module "policy
administration UI").

One entity: `PolicyVersion` - a single versioned snapshot of one policy
document's content (`app.domain.policy_admin.rule_dsl.PolicyDocumentContent`,
stored as JSON). `policy_id` is a caller-chosen namespaced key (e.g. the
seeded `fixtures/policies/policy_v1.json`'s own `"demo-policy"`); `version`
is a sequential integer `policy_admin_service.import_policy_version` assigns
per `(organization_id, policy_id)`, never reused. At most one `ACTIVE` row
exists per `(organization_id, policy_id)` at a time - enforced by
`policy_admin_service.activate_policy_version` archiving the previous
`ACTIVE` row in the same transaction, the same app-level invariant
(never a DB constraint) `investigation_service.sync_incident_for_session`'s
"one open incident per session" already relies on.

No foreign-looking id here is a real FK - the standing no-cross-table-FK
convention every other module already follows.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.db import Base
from app.core.identifiers import IdentifierError
from app.core.models import CommonEntityMixin
from app.domain.policy_admin.enums import PolicyVersionStatus


def _utcnow() -> datetime:
    return datetime.now(UTC)


class PolicyVersion(CommonEntityMixin, Base):
    """One versioned snapshot of a policy document (AG-T081)."""

    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "policy_id", "version", name="uq_policy_version_org_policy_version"
        ),
    )

    policy_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=PolicyVersionStatus.DRAFT.value
    )
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    change_summary: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Last dry-run test summary (`rule_dsl.PolicyTestRunSummary`, as JSON)
    # persisted against this version, so the API/UI can show "last tested:
    # N/M passed" without re-running the corpus every time the version is
    # fetched - the same "persist the outcome, don't recompute on read"
    # posture `AssuranceRun` already established for a different lifecycle.
    test_summary: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)

    @validates("status")
    def _validate_status(self, _key: str, value: str) -> str:
        try:
            PolicyVersionStatus(value)
        except ValueError as exc:
            allowed = ", ".join(member.value for member in PolicyVersionStatus)
            raise IdentifierError(f"status {value!r} must be one of: {allowed}") from exc
        return value


__all__ = ["PolicyVersion"]
