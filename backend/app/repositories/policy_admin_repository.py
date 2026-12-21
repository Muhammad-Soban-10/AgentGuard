"""Policy administration repository (AG-T081; ADR-0001's
`app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

from typing import Any, cast

from app.domain.policy_admin.enums import PolicyVersionStatus
from app.domain.policy_admin.models import PolicyVersion
from app.repositories.base import OrganizationScopedRepository


class PolicyVersionRepository(OrganizationScopedRepository[PolicyVersion]):
    model = PolicyVersion

    def list_versions_for_policy(self, policy_id: str) -> list[PolicyVersion]:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).policy_id == policy_id)
            .order_by(cast(Any, self.model).version.desc())
        )
        return list(self.session.execute(query).scalars().all())

    def get_version(self, policy_id: str, version: int) -> PolicyVersion | None:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).policy_id == policy_id)
            .where(cast(Any, self.model).version == version)
        )
        return self.session.execute(query).scalars().first()

    def get_active(self, policy_id: str) -> PolicyVersion | None:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).policy_id == policy_id)
            .where(cast(Any, self.model).status == PolicyVersionStatus.ACTIVE.value)
        )
        return self.session.execute(query).scalars().first()

    def max_version_number(self, policy_id: str) -> int:
        """The highest existing `version` number for `policy_id` (0 if none
        exists yet) - `policy_admin_service.import_policy_version` assigns
        the next draft `max_version_number(...) + 1`, so version numbers are
        sequential and never reused, matching `investigation_repository`'s
        `AssuranceRunRepository.get_latest`-style "compute from existing
        rows, do not track a separate counter" approach."""
        versions = self.list_versions_for_policy(policy_id)
        if not versions:
            return 0
        return max(version.version for version in versions)

    def list_known_policy_ids(self) -> list[str]:
        """Every distinct `policy_id` this organization has ever imported a
        version for, newest-created first within each id's own group -
        used to populate the admin UI's policy picker without requiring the
        caller to already know which policy_ids exist."""
        rows = list(self.session.execute(self.scope.query(self.model)).scalars().all())
        seen: dict[str, None] = {}
        for row in sorted(rows, key=lambda r: r.created_at):
            seen[row.policy_id] = None
        return list(seen.keys())


__all__ = ["PolicyVersionRepository"]
