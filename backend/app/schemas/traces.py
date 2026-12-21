"""Execution trace API schemas (spec §5.4 `/traces`).

Two read shapes on purpose, not one with an optional field:
`GatewayEventRead` (no payload) is what list endpoints return, and
`GatewayEventDetailRead` (with payload) is what a single privileged fetch
returns. Splitting them at the type level means a payload cannot leak into a
list response by someone forgetting to exclude a field.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class GatewayEventRead(BaseModel):
    """List shape - identifiers and classification only, never content."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    correlation_id: str
    session_id: str
    action_id: str
    event_type: str
    trust_zone: str | None


class GatewayEventDetailRead(GatewayEventRead):
    """Detail shape - adds the payload. Only returned by the `AUDIT_READ`
    gated endpoint, which records the access as evidence access."""

    payload: dict[str, Any]


__all__ = ["GatewayEventDetailRead", "GatewayEventRead"]
