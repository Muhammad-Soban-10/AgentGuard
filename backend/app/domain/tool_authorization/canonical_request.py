"""Canonical tool authorization request (AG-T055).

`ToolAuthorizationRequest` is the one shape every later stage of the
firewall (classification, policy evaluation, execution-token issuance)
reads instead of a raw, ad hoc request object - "subject, agent, session,
delegation, tool, target, args digest, data classes and correlation ID"
(this task's own wording, and this model's field list, in the same order).

Raw arguments are digested (never stored verbatim) the same way
`app.domain.registry.schema_hash.hash_tool_schema` and
`app.domain.mcp_trust.fingerprint.compute_tool_fingerprint` already
canonicalize other things - `sort_keys=True`, no incidental whitespace -
so two logically identical argument dicts that merely differ in key order
always produce the same digest, and the digest is what AG-T059's
execution token ends up bound to, not the raw arguments themselves.
"""

from __future__ import annotations

import hashlib
import json
import uuid

from pydantic import BaseModel, ConfigDict, Field


def canonicalize_arguments(arguments: dict[str, object]) -> str:
    """A stable SHA-256 hex digest of a tool call's arguments."""
    canonical = json.dumps(arguments, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ToolAuthorizationRequest(BaseModel):
    """The canonical, immutable shape of one tool-invocation authorization
    request (AG-T055)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    correlation_id: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=255)
    agent_id: uuid.UUID
    session_id: uuid.UUID
    delegation_grant_id: uuid.UUID | None = None
    tool_registry_entry_id: uuid.UUID
    target: str = Field(min_length=1, max_length=2048)
    arguments_digest: str = Field(min_length=64, max_length=64)
    data_classes: list[str] = Field(default_factory=list, max_length=20)


def build_authorization_request(
    *,
    correlation_id: str,
    subject: str,
    agent_id: uuid.UUID,
    session_id: uuid.UUID,
    tool_registry_entry_id: uuid.UUID,
    target: str,
    arguments: dict[str, object],
    data_classes: list[str] | None = None,
    delegation_grant_id: uuid.UUID | None = None,
) -> ToolAuthorizationRequest:
    """Build a `ToolAuthorizationRequest` from raw inputs, digesting
    `arguments` via `canonicalize_arguments` rather than accepting a
    caller-supplied digest - the digest is always derived, never
    trusted as given."""
    return ToolAuthorizationRequest(
        correlation_id=correlation_id,
        subject=subject,
        agent_id=agent_id,
        session_id=session_id,
        delegation_grant_id=delegation_grant_id,
        tool_registry_entry_id=tool_registry_entry_id,
        target=target,
        arguments_digest=canonicalize_arguments(arguments),
        data_classes=list(data_classes or []),
    )


__all__ = [
    "ToolAuthorizationRequest",
    "build_authorization_request",
    "canonicalize_arguments",
]
