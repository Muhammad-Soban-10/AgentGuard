"""AG-T031 evidence: MCP telemetry contract tests."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from app.domain.mcp_telemetry import (
    MCP_MESSAGE_KINDS,
    McpServerMetadataMessage,
    McpToolCallMessage,
    McpToolListMessage,
    McpToolResultMessage,
    normalize_mcp_message,
)
from app.schemas.events import ContextPayload, ToolCallPayload, ToolResultPayload


def test_the_four_mcp_message_kinds_are_declared() -> None:
    assert {"tool_list", "tool_call", "tool_result", "server_metadata"} == MCP_MESSAGE_KINDS


# --- tool_call -> ToolCallPayload ---


def test_tool_call_normalizes_to_a_tool_call_payload() -> None:
    event_type, payload = normalize_mcp_message(
        "tool_call", {"tool_name": "search", "arguments": {"query": "weather"}}
    )

    assert event_type == "tool_call"
    assert isinstance(payload, ToolCallPayload)
    assert payload.tool_name == "search"
    assert payload.arguments == {"query": "weather"}


def test_tool_call_defaults_arguments_to_empty_dict() -> None:
    _, payload = normalize_mcp_message("tool_call", {"tool_name": "ping"})
    assert isinstance(payload, ToolCallPayload)
    assert payload.arguments == {}


def test_tool_call_missing_tool_name_is_rejected() -> None:
    with pytest.raises(ValidationError):
        normalize_mcp_message("tool_call", {"arguments": {}})


# --- tool_result -> ToolResultPayload ---


def test_successful_tool_result_normalizes_to_status_success() -> None:
    event_type, payload = normalize_mcp_message(
        "tool_result", {"tool_name": "search", "is_error": False, "content": "42 degrees"}
    )

    assert event_type == "tool_result"
    assert isinstance(payload, ToolResultPayload)
    assert payload.status == "success"
    assert payload.result == "42 degrees"


def test_errored_tool_result_normalizes_to_status_error() -> None:
    _, payload = normalize_mcp_message(
        "tool_result", {"tool_name": "search", "is_error": True, "content": "timeout"}
    )
    assert isinstance(payload, ToolResultPayload)
    assert payload.status == "error"
    assert payload.result == "timeout"


def test_tool_result_defaults_is_error_to_false() -> None:
    _, payload = normalize_mcp_message("tool_result", {"tool_name": "ping", "content": "pong"})
    assert isinstance(payload, ToolResultPayload)
    assert payload.status == "success"


# --- tool_list -> ContextPayload ---


def test_tool_list_normalizes_to_a_context_payload_summarizing_tools() -> None:
    event_type, payload = normalize_mcp_message(
        "tool_list",
        {
            "tools": [
                {"name": "search", "description": "search the web"},
                {"name": "ping", "description": None},
            ]
        },
    )

    assert event_type == "context"
    assert isinstance(payload, ContextPayload)
    assert payload.source == "mcp:tool_list"
    decoded = json.loads(payload.content)
    assert decoded == [
        {"name": "search", "description": "search the web"},
        {"name": "ping", "description": None},
    ]


def test_tool_list_defaults_to_an_empty_list() -> None:
    _, payload = normalize_mcp_message("tool_list", {})
    assert isinstance(payload, ContextPayload)
    assert json.loads(payload.content) == []


def test_tool_list_drops_unknown_fields_on_each_tool_entry() -> None:
    _, payload = normalize_mcp_message(
        "tool_list",
        {"tools": [{"name": "search", "description": "x", "inputSchema": {"type": "object"}}]},
    )
    assert isinstance(payload, ContextPayload)
    decoded = json.loads(payload.content)
    assert decoded == [{"name": "search", "description": "x"}]


# --- server_metadata -> ContextPayload ---


def test_server_metadata_normalizes_to_a_context_payload() -> None:
    event_type, payload = normalize_mcp_message(
        "server_metadata",
        {
            "server_name": "acme-mcp",
            "server_version": "1.2.3",
            "capabilities": ["tools", "resources"],
        },
    )

    assert event_type == "context"
    assert isinstance(payload, ContextPayload)
    assert payload.source == "mcp:server_metadata"
    decoded = json.loads(payload.content)
    assert decoded == {
        "server_name": "acme-mcp",
        "server_version": "1.2.3",
        "capabilities": ["tools", "resources"],
    }


def test_server_metadata_missing_server_name_is_rejected() -> None:
    with pytest.raises(ValidationError):
        normalize_mcp_message("server_metadata", {"server_version": "1.0"})


# --- lenient raw parsing: unknown fields on the raw message are dropped, not rejected ---


def test_unknown_top_level_fields_on_a_raw_message_are_ignored_not_rejected() -> None:
    event_type, payload = normalize_mcp_message(
        "tool_call",
        {"tool_name": "search", "arguments": {}, "jsonrpc": "2.0", "id": 7},
    )
    assert event_type == "tool_call"
    assert isinstance(payload, ToolCallPayload)


# --- the raw message models themselves ---


def test_raw_message_models_parse_directly() -> None:
    assert McpToolCallMessage.model_validate({"tool_name": "x"}).tool_name == "x"
    assert McpToolResultMessage.model_validate({"tool_name": "x"}).is_error is False
    assert McpToolListMessage.model_validate({}).tools == []
    metadata = McpServerMetadataMessage.model_validate({"server_name": "s"})
    assert metadata.capabilities == []
