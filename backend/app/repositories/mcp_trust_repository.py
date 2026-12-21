"""MCP Trust/Tool Registry repositories (AG-T052; ADR-0001's
`app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from app.domain.mcp_trust.models import ToolFingerprintRecord
from app.repositories.base import OrganizationScopedRepository


class ToolFingerprintRecordRepository(OrganizationScopedRepository[ToolFingerprintRecord]):
    model = ToolFingerprintRecord

    def latest_for_tool(self, tool_registry_entry_id: uuid.UUID) -> ToolFingerprintRecord | None:
        """The most recent observation for one tool, or `None` if it has
        never been observed - the baseline `has_capability_changed`
        compares a new observation against (AG-T053's evidence)."""
        records = [
            record
            for record in self.list_all()
            if record.tool_registry_entry_id == tool_registry_entry_id
        ]
        if not records:
            return None
        return max(records, key=lambda record: cast(Any, record.observed_at))

    def list_for_tool(self, tool_registry_entry_id: uuid.UUID) -> list[ToolFingerprintRecord]:
        """The full observation history for one tool, oldest first."""
        records = [
            record
            for record in self.list_all()
            if record.tool_registry_entry_id == tool_registry_entry_id
        ]
        return sorted(records, key=lambda record: cast(Any, record.observed_at))


__all__ = ["ToolFingerprintRecordRepository"]
