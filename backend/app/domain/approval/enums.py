"""Approval/Sandbox/Human Oversight vocabulary (AG-T070; spec module 10,
ADR-0001)."""

from __future__ import annotations

from enum import StrEnum


class ApprovalStatus(StrEnum):
    """An `ApprovalRequest`'s lifecycle state. `PENDING` is the only
    non-terminal state; `APPROVED`/`DENIED`/`CANCELLED`/`EXPIRED` are all
    terminal and, once reached, are never flipped by a later
    approve/deny/cancel call - the same idempotent-and-final shape
    `app.services.agent_sessions_service.revoke_session` already
    established for revocation (AG-T070), extended a 2nd time to cover
    AG-T072's cancellation and timeout-expiry outcomes."""

    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class SandboxExecutionMode(StrEnum):
    """How a sandbox/dry-run preview (AG-T071) was produced.

    `FIXTURE` - the caller supplies a canned response representing what a
    sandboxed/stubbed invocation of the tool would return; this module
    never invokes a real tool, it only records and redacts the fixture
    content it is handed.

    `SAFE_PREVIEW` - no fixture is available; the preview is built purely
    from data AgentGuard already knows about the request itself (target,
    argument digest, risk summary) with no fabricated output at all - the
    "supported safe preview" the task names for tools with no fixture."""

    FIXTURE = "fixture"
    SAFE_PREVIEW = "safe_preview"


__all__ = ["ApprovalStatus", "SandboxExecutionMode"]
