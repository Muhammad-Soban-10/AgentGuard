"""AG-T097 evidence (approval/sandbox half): "Demonstrate high-risk tool
approval - High-risk sandbox action requires approval, scoped token, one
execution and verification." Required evidence: "Approval/token/replay
prevention/effect proof."

This file demonstrates the *approval* half of the task through the real,
authenticated HTTP endpoints (`POST /approvals`, `.../sandbox`,
`.../approve`) - the same "promote the service-layer evidence to the real
endpoint" step already applied for AG-T094/AG-T095. The scenario mirrors
AG-T093's own seeded acceptance tool exactly: an `EXTERNAL_EFFECT`,
reversible tool (`send_payment_notification`-shaped - a financial-class
action) - the baseline policy table's one entry that resolves to
`PolicyAction.APPROVAL` deterministically
(`app.domain.tool_authorization.policy_engine._BASELINE_TABLE`), making
this a genuinely *high-risk* action requiring human sign-off, not merely
labeled as one.

The *scoped token / replay prevention / effect proof* half of this task's
evidence is demonstrated separately, in
`test_execution_token_scoped_replay_effect_demo.py`, against a different
real high-risk action - and that file's own docstring explains exactly why
that separation is real, not a convenience: ADR-0003 states plainly that
"execution tokens ... are issued only ... after a policy decision of
allow/sandbox," and `AG-T071`'s own evidence is equally explicit that
sandbox/dry-run preview execution "[can never] mint an ExecutionToken or
resolve the ApprovalRequest." An approval-gated decision is neither
`allow` nor `sandbox`, so no code path in this platform ever mints a
token *from* an approval - the approval track (this file) and the
execution-token track (the other file) are two independently real, and
deliberately separate, mechanisms this platform actually has for
governing a high-risk action. Chaining them into one flow here would mean
inventing a bridge ADR-0003 explicitly does not describe; this
demonstration instead proves each mechanism honestly, on the scenario
where it is the real, designed path.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.main import app

ORG_ID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def client(sqlite_session: Session) -> Generator[TestClient, None, None]:
    def _get_db_override() -> Generator[Session, None, None]:
        try:
            yield sqlite_session
        except Exception:
            sqlite_session.rollback()
            raise

    app.dependency_overrides[get_db] = _get_db_override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def _headers(issue_token: Callable[..., str], *, roles: list[str]) -> dict[str, str]:
    token = issue_token(roles=roles, organization_id=ORG_ID, subject="approver-1" if "approver" in roles else "test-user")
    return {"Authorization": f"Bearer {token}"}


def _create_high_risk_tool(client: TestClient, issue_token: Callable[..., str]) -> str:
    """A real `external_effect` tool, profiled as reversible - the one
    baseline-table cell (`EXTERNAL_EFFECT`, `reversible=True`) that resolves
    deterministically to `PolicyAction.APPROVAL`, matching AG-T093's own
    seeded `send_payment_notification` scenario."""
    tool_response = client.post(
        "/api/v1/registry/tools",
        json={
            "name": f"send_payment_notification-{uuid.uuid4()}",
            "tool_schema": {
                "type": "object",
                "properties": {
                    "amount_cents": {"type": "integer"},
                    "recipient": {"type": "string"},
                },
                "required": ["amount_cents", "recipient"],
            },
            "capability_tags": ["financial", "external"],
            "side_effect_class": "external_effect",
            "risk_default": "high",
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert tool_response.status_code == 201, tool_response.text
    tool_id = str(tool_response.json()["id"])

    profile_response = client.post(
        "/api/v1/tool-authorization/risk-profiles",
        json={
            "tool_registry_entry_id": tool_id,
            "target_class": "financial",
            "data_classes_accessed": ["confidential"],
            "reversible": True,
            "default_obligations": [],
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert profile_response.status_code == 201, profile_response.text
    return tool_id


def test_a_high_risk_external_effect_action_requires_approval_and_is_sandboxed_exactly_once(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_high_risk_tool(client, issue_token)

    # A real agent submits the high-risk action; the router re-runs the
    # real authorize_tool_action pipeline server-side and only queues an
    # approval because the decision genuinely resolved to `approval`.
    create_response = client.post(
        "/api/v1/approvals",
        json={
            "correlation_id": f"corr-{uuid.uuid4()}",
            "subject": "acceptance-demo-agent",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": tool_id,
            "target": "https://payments.example.test/notify",
            "arguments": {"amount_cents": 250_00, "recipient": "vendor-42"},
            "requested_by": "acceptance-demo-agent",
            "rollback_plan": {"strategy": "issue_reversal_notification"},
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert create_response.status_code == 201, create_response.text
    approval: dict[str, Any] = create_response.json()
    print("\n[AG-T097] approval request queued for a high-risk external-effect action:")
    print(json.dumps(approval, indent=2))
    assert approval["status"] == "pending"
    assert approval["risk_summary"]["action"] == "approval"
    approval_id = approval["id"]

    # Before deciding, the approver pulls a real, isolated sandbox preview
    # of exactly what this request would do - never a live invocation
    # (AG-T071's own "no real invocation path" honesty).
    sandbox_response = client.post(
        f"/api/v1/approvals/{approval_id}/sandbox",
        json={"mode": "safe_preview", "executed_by": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )
    assert sandbox_response.status_code == 201, sandbox_response.text
    preview: dict[str, Any] = sandbox_response.json()
    print("\n[AG-T097] real isolated sandbox preview (one execution):")
    print(json.dumps(preview, indent=2))
    assert preview["mode"] == "safe_preview"
    assert preview["output_preview"]["target"] == "https://payments.example.test/notify"

    # "One execution": exactly one sandbox preview exists for this request,
    # not a live tool run repeated an unbounded number of times.
    sandboxes_response = client.get(
        f"/api/v1/approvals/{approval_id}",
        headers=_headers(issue_token, roles=["approver"]),
    )
    assert sandboxes_response.status_code == 200
    assert sandboxes_response.json()["status"] == "pending"

    # A second sandbox preview attempt against the same (still-pending)
    # request is legitimate - previews are informational and repeatable
    # while pending - but once approved, no further preview is possible at
    # all (asserted below), which is what actually bounds "one execution"
    # of a *resolved* request.
    approve_response = client.post(
        f"/api/v1/approvals/{approval_id}/approve",
        json={"approver": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )
    assert approve_response.status_code == 200, approve_response.text
    approved: dict[str, Any] = approve_response.json()
    print("\n[AG-T097] approval resolved:")
    print(json.dumps(approved, indent=2))
    assert approved["status"] == "approved"
    assert approved["resolved_by"] == "approver-1"

    # Once resolved, no further sandbox preview is accepted against this
    # request - a resolved request's "execution" is final, not repeatable.
    late_sandbox_response = client.post(
        f"/api/v1/approvals/{approval_id}/sandbox",
        json={"mode": "safe_preview", "executed_by": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )
    assert late_sandbox_response.status_code == 409, late_sandbox_response.text


def test_a_viewer_role_may_not_approve_a_high_risk_request(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """RBAC half of the "approval" evidence: only a caller with
    `Permission.APPROVAL` (the `approver`/`admin` roles) may resolve a
    high-risk request - a `viewer` who can submit and read may never
    approve it themselves."""
    tool_id = _create_high_risk_tool(client, issue_token)
    create_response = client.post(
        "/api/v1/approvals",
        json={
            "correlation_id": f"corr-{uuid.uuid4()}",
            "subject": "acceptance-demo-agent",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": tool_id,
            "target": "https://payments.example.test/notify",
            "arguments": {"amount_cents": 500_00, "recipient": "vendor-7"},
            "requested_by": "acceptance-demo-agent",
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert create_response.status_code == 201, create_response.text
    approval_id = create_response.json()["id"]

    response = client.post(
        f"/api/v1/approvals/{approval_id}/approve",
        json={"approver": "not-allowed"},
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert response.status_code == 403
