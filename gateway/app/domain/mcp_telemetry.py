"""Ingest MCP message telemetry (AG-T031).

An MCP (Model Context Protocol) session exchanges several distinct message
shapes that are not, themselves, any of `GatewayEnvelope`'s event types
(AG-T023) - `tools/list` responses, `tools/call` requests and their
results, and server `initialize` metadata all have their own JSON-RPC-ish
shape. Rather than inventing a second, parallel schema/validation system
just for MCP traffic, this module's whole job is to *normalize* each raw
MCP message kind into one of AG-T026's existing, already-tested,
already-bounded payload types (`ToolCallPayload`, `ToolResultPayload`,
`ContextPayload`) plus the `GatewayEventType` it belongs under - so
everything downstream of normalization (hooks, redaction, streaming,
persistence) sees the exact same shapes it already handles for any other
gateway traffic, MCP or not.

The raw-message models below are intentionally permissive (`extra="ignore"`)
- an MCP server is an external, evolving protocol implementation this
gateway does not control, and a new/unknown field on a raw message should
not by itself break normalization. Everything that *does* get carried
forward is then re-validated through the strict (`extra="forbid"`, bounded)
AG-T026 payload models, so the leniency never reaches anything that gets
logged, redacted, hooked on, or persisted.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.envelope import GatewayEventType
from app.schemas.events import ContextPayload, ToolCallPayload, ToolResultPayload

McpMessageKind = Literal["tool_list", "tool_call", "tool_result", "server_metadata"]

MCP_MESSAGE_KINDS: frozenset[McpMessageKind] = frozenset(
    {"tool_list", "tool_call", "tool_result", "server_metadata"}
)

_MAX_TOOL_LIST_ENTRIES = 200
_MAX_CAPABILITIES = 100


class McpToolDescriptor(BaseModel):
    """One entry of an MCP `tools/list` response. Only the fields this
    gateway actually needs to observe are kept - notably not the tool's
    full JSON schema, mirroring AG-T018's registry decision to persist a
    `schema_digest` rather than the raw schema."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)


class McpToolListMessage(BaseModel):
    """Raw `tools/list` response from an MCP server."""

    model_config = ConfigDict(extra="ignore")

    tools: list[McpToolDescriptor] = Field(default_factory=list, max_length=_MAX_TOOL_LIST_ENTRIES)


class McpToolCallMessage(BaseModel):
    """Raw `tools/call` request sent to an MCP server."""

    model_config = ConfigDict(extra="ignore")

    tool_name: str = Field(min_length=1, max_length=200)
    arguments: dict[str, Any] = Field(default_factory=dict, max_length=32)


class McpToolResultMessage(BaseModel):
    """Raw `tools/call` response from an MCP server."""

    model_config = ConfigDict(extra="ignore")

    tool_name: str = Field(min_length=1, max_length=200)
    is_error: bool = False
    content: str = Field(default="", max_length=32_000)


class McpServerMetadataMessage(BaseModel):
    """Raw `initialize` response metadata from an MCP server."""

    model_config = ConfigDict(extra="ignore")

    server_name: str = Field(min_length=1, max_length=200)
    server_version: str = Field(default="", max_length=100)
    capabilities: list[str] = Field(default_factory=list, max_length=_MAX_CAPABILITIES)


_RAW_MESSAGE_MODELS: dict[McpMessageKind, type[BaseModel]] = {
    "tool_list": McpToolListMessage,
    "tool_call": McpToolCallMessage,
    "tool_result": McpToolResultMessage,
    "server_metadata": McpServerMetadataMessage,
}


def normalize_mcp_message(
    kind: McpMessageKind, raw: dict[str, Any]
) -> tuple[GatewayEventType, BaseModel]:
    """Parse a raw MCP message of the given `kind` and return the
    `(GatewayEventType, payload)` pair it normalizes to, using AG-T026's
    existing payload schemas exclusively - never a bespoke MCP-only shape.

    Raises `pydantic.ValidationError` (from either the lenient raw-message
    parse or the strict target-payload parse) if `raw` cannot be normalized
    - the same "fail loud, never best-effort" contract every other schema
    in this codebase follows. `KeyError`-free by construction: `kind` is
    typed as `McpMessageKind`, so an unrecognized kind is a type error at
    the call site, not a runtime lookup failure a caller has to guard.
    """
    raw_model = _RAW_MESSAGE_MODELS[kind]
    parsed = raw_model.model_validate(raw)

    if isinstance(parsed, McpToolCallMessage):
        return "tool_call", ToolCallPayload(tool_name=parsed.tool_name, arguments=parsed.arguments)

    if isinstance(parsed, McpToolResultMessage):
        return "tool_result", ToolResultPayload(
            tool_name=parsed.tool_name,
            status="error" if parsed.is_error else "success",
            result=parsed.content,
        )

    if isinstance(parsed, McpToolListMessage):
        tools_summary = [
            {"name": tool.name, "description": tool.description} for tool in parsed.tools
        ]
        return "context", ContextPayload(source="mcp:tool_list", content=json.dumps(tools_summary))

    if isinstance(parsed, McpServerMetadataMessage):
        metadata = {
            "server_name": parsed.server_name,
            "server_version": parsed.server_version,
            "capabilities": parsed.capabilities,
        }
        return "context", ContextPayload(source="mcp:server_metadata", content=json.dumps(metadata))

    # Unreachable: every branch of McpMessageKind is handled above, and
    # _RAW_MESSAGE_MODELS only ever produces one of the four types checked.
    raise AssertionError(f"unhandled MCP raw message type: {type(parsed).__name__}")


__all__ = [
    "MCP_MESSAGE_KINDS",
    "McpMessageKind",
    "McpServerMetadataMessage",
    "McpToolCallMessage",
    "McpToolDescriptor",
    "McpToolListMessage",
    "McpToolResultMessage",
    "normalize_mcp_message",
]
