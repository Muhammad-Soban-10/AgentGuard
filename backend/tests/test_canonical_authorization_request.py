"""AG-T055 evidence: canonical-request schema tests.

`ToolAuthorizationRequest` carries exactly the fields this task names -
"subject, agent, session, delegation, tool, target, args digest, data
classes and correlation ID" - and `canonicalize_arguments`/
`build_authorization_request` must produce a stable digest regardless of
key order, and a different digest whenever the arguments actually differ
(the same stability/change contract `test_mcp_tool_fingerprinting.py`
already proves for schema fingerprints, proven here for tool arguments).
"""

from __future__ import annotations

import uuid

import pytest

from app.domain.tool_authorization.canonical_request import (
    ToolAuthorizationRequest,
    build_authorization_request,
    canonicalize_arguments,
)


def test_canonicalize_arguments_is_stable_under_key_reordering() -> None:
    first: dict[str, object] = {"path": "/tmp/report.csv", "mode": "read"}
    reordered: dict[str, object] = {"mode": "read", "path": "/tmp/report.csv"}
    assert canonicalize_arguments(first) == canonicalize_arguments(reordered)


def test_canonicalize_arguments_differs_when_a_value_differs() -> None:
    assert canonicalize_arguments({"path": "/tmp/a.csv"}) != canonicalize_arguments(
        {"path": "/tmp/b.csv"}
    )


def test_build_authorization_request_carries_every_named_field() -> None:
    agent_id, session_id, tool_id, grant_id = (
        uuid.uuid4(),
        uuid.uuid4(),
        uuid.uuid4(),
        uuid.uuid4(),
    )
    arguments: dict[str, object] = {"path": "/tmp/report.csv"}

    request = build_authorization_request(
        correlation_id="corr-1",
        subject="user-1",
        agent_id=agent_id,
        session_id=session_id,
        delegation_grant_id=grant_id,
        tool_registry_entry_id=tool_id,
        target="/tmp/report.csv",
        arguments=arguments,
        data_classes=["internal"],
    )

    assert request.correlation_id == "corr-1"
    assert request.subject == "user-1"
    assert request.agent_id == agent_id
    assert request.session_id == session_id
    assert request.delegation_grant_id == grant_id
    assert request.tool_registry_entry_id == tool_id
    assert request.target == "/tmp/report.csv"
    assert request.arguments_digest == canonicalize_arguments(arguments)
    assert request.data_classes == ["internal"]


def test_build_authorization_request_defaults_delegation_and_data_classes() -> None:
    request = build_authorization_request(
        correlation_id="corr-2",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/tmp/report.csv",
        arguments={},
    )

    assert request.delegation_grant_id is None
    assert request.data_classes == []


def test_two_requests_differing_only_in_argument_key_order_have_the_same_digest() -> None:
    agent_id, session_id, tool_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    first = build_authorization_request(
        correlation_id="corr-3",
        subject="user-1",
        agent_id=agent_id,
        session_id=session_id,
        tool_registry_entry_id=tool_id,
        target="/tmp/report.csv",
        arguments={"a": 1, "b": 2},
    )
    second = build_authorization_request(
        correlation_id="corr-3",
        subject="user-1",
        agent_id=agent_id,
        session_id=session_id,
        tool_registry_entry_id=tool_id,
        target="/tmp/report.csv",
        arguments={"b": 2, "a": 1},
    )

    assert first.arguments_digest == second.arguments_digest


def test_the_request_model_is_frozen_and_rejects_unknown_fields() -> None:
    request = build_authorization_request(
        correlation_id="corr-4",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/tmp/report.csv",
        arguments={},
    )

    with pytest.raises(Exception):  # noqa: B017 - pydantic ValidationError on a frozen model
        request.subject = "someone-else"

    with pytest.raises(Exception):  # noqa: B017 - pydantic ValidationError on an unknown field
        ToolAuthorizationRequest.model_validate(
            {
                "correlation_id": "corr-5",
                "subject": "user-1",
                "agent_id": uuid.uuid4(),
                "session_id": uuid.uuid4(),
                "tool_registry_entry_id": uuid.uuid4(),
                "target": "/tmp/report.csv",
                "arguments_digest": "0" * 64,
                "data_classes": [],
                "unexpected_field": "not allowed",
            }
        )
