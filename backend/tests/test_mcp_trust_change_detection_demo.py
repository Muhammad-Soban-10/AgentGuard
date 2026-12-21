"""AG-T096 evidence: "Demonstrate MCP trust change detection - Fixture tool
schema changes and trust state is downgraded with alert." Required
evidence: "Before/after schema digests and alert."

`test_mcp_change_alerts.py` (AG-T053) and `test_tool_authorization_api.py`'s
own `test_trust_diff_example_...` (AG-T060) already prove this mechanism
works - the first at the service layer, the second at the real HTTP layer
but with inline ad hoc schemas. What AG-T096 asks for specifically is the
*digest* evidence ("before/after schema digests") captured against the
real, named fixture pair this repo already ships for exactly this scenario
- `fixtures/mcp/tool_catalog_v1.json` / `tool_catalog_v2_changed.json`
(AG-T018's own "MCP tool schema change" fixture, per `fixtures/README.md`)
- driven through the real, authenticated HTTP endpoint end to end: register
a real MCP server and tool via the registry API, observe the tool's v1
schema, then observe its real v2 (changed) schema and its unchanged
sibling tool's v2 schema, capturing the actual before/after digest values
and the resulting alert (and, for the sibling, the real proof that an
unchanged schema never raises one).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.domain.mcp_trust.fingerprint import compute_tool_fingerprint
from app.domain.registry.schema_hash import hash_tool_schema
from app.main import app

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures" / "mcp"
ORG_ID = "11111111-1111-4111-8111-111111111111"

with (FIXTURES_DIR / "tool_catalog_v1.json").open(encoding="utf-8") as _f:
    _CATALOG_V1 = {entry["tool_id"]: entry for entry in json.load(_f)}
with (FIXTURES_DIR / "tool_catalog_v2_changed.json").open(encoding="utf-8") as _f:
    _CATALOG_V2 = {entry["tool_id"]: entry for entry in json.load(_f)}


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
    token = issue_token(roles=roles, organization_id=ORG_ID)
    return {"Authorization": f"Bearer {token}"}


def _create_mcp_server(client: TestClient, issue_token: Callable[..., str]) -> str:
    response = client.post(
        "/api/v1/registry/mcp-servers",
        json={
            "name": f"acceptance-mcp-server-{uuid.uuid4()}",
            "endpoint_reference": "https://mcp.acceptance.example.test",
            "transport": "http",
            "owner": "team-platform",
            "trust_state": "trusted",
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _create_tool(
    client: TestClient, issue_token: Callable[..., str], *, mcp_server_id: str, v1_tool_id: str
) -> str:
    v1 = _CATALOG_V1[v1_tool_id]
    response = client.post(
        "/api/v1/registry/tools",
        json={
            "mcp_server_id": mcp_server_id,
            "name": v1["tool_id"],
            "tool_schema": v1["schema"],
            "capability_tags": [],
            "side_effect_class": "write",
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _observe(
    client: TestClient,
    issue_token: Callable[..., str],
    *,
    tool_registry_entry_id: str,
    mcp_server_id: str,
    fixture_tool_id: str,
    catalog: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    entry = catalog[fixture_tool_id]
    response = client.post(
        "/api/v1/tool-authorization/change-alert",
        json={
            "tool_registry_entry_id": tool_registry_entry_id,
            "mcp_server_id": mcp_server_id,
            "schema": entry["schema"],
            "description": entry["description"],
            "changed_by": "mcp-monitor",
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_a_real_fixture_schema_change_downgrades_trust_with_before_after_digests(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """`tool-update-tag`'s real fixture pair: its schema gains a
    `destination` property and its description changes between v1 and v2.
    This is the changed half of the real "one tool changed, one didn't"
    fixture pair `test_mcp_change_alerts.py` already established at the
    service layer - proven here through the real, authenticated HTTP
    endpoint, with the actual before/after digest values captured as
    evidence."""
    server_id = _create_mcp_server(client, issue_token)
    tool_id = _create_tool(
        client, issue_token, mcp_server_id=server_id, v1_tool_id="tool-update-tag"
    )

    v1 = _CATALOG_V1["tool-update-tag"]
    v2 = _CATALOG_V2["tool-update-tag"]
    before_schema_digest = hash_tool_schema(v1["schema"])
    after_schema_digest = hash_tool_schema(v2["schema"])
    before_fingerprint = compute_tool_fingerprint(v1["schema"], v1["description"])
    after_fingerprint = compute_tool_fingerprint(v2["schema"], v2["description"])
    assert before_schema_digest != after_schema_digest
    assert before_fingerprint != after_fingerprint

    baseline = _observe(
        client,
        issue_token,
        tool_registry_entry_id=tool_id,
        mcp_server_id=server_id,
        fixture_tool_id="tool-update-tag",
        catalog=_CATALOG_V1,
    )
    print("\n[AG-T096] baseline observation (v1, tool-update-tag):")
    print(json.dumps(baseline, indent=2))
    assert baseline["changed"] is False
    assert baseline["trust_downgraded"] is False
    assert baseline["fingerprint"] == before_fingerprint

    alert = _observe(
        client,
        issue_token,
        tool_registry_entry_id=tool_id,
        mcp_server_id=server_id,
        fixture_tool_id="tool-update-tag",
        catalog=_CATALOG_V2,
    )
    print("\n[AG-T096] change alert (v2, tool-update-tag):")
    print(json.dumps(alert, indent=2))

    # --- the "before/after schema digests" evidence itself -------------
    assert alert["fingerprint"] == after_fingerprint
    assert alert["fingerprint"] != baseline["fingerprint"]

    # --- the alert -------------------------------------------------------
    assert alert["changed"] is True
    assert alert["trust_downgraded"] is True
    assert alert["previous_trust_state"] == "trusted"
    assert alert["new_trust_state"] == "restricted"

    server_response = client.get(
        f"/api/v1/registry/mcp-servers/{server_id}",
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert server_response.status_code == 200
    assert server_response.json()["trust_state"] == "restricted"


def test_the_fixture_pairs_unchanged_sibling_tool_never_triggers_an_alert(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """`tool-read-status` is byte-for-byte identical between the two real
    catalog fixture versions - the negative control from the same fixture
    pair, proven here at the real HTTP endpoint: a server that legitimately
    has an unrelated changed tool must not have its trust touched by an
    unrelated *unchanged* one."""
    server_id = _create_mcp_server(client, issue_token)
    tool_id = _create_tool(
        client, issue_token, mcp_server_id=server_id, v1_tool_id="tool-read-status"
    )

    v1 = _CATALOG_V1["tool-read-status"]
    v2 = _CATALOG_V2["tool-read-status"]
    assert hash_tool_schema(v1["schema"]) == hash_tool_schema(v2["schema"])
    assert v1["description"] == v2["description"]

    _observe(
        client,
        issue_token,
        tool_registry_entry_id=tool_id,
        mcp_server_id=server_id,
        fixture_tool_id="tool-read-status",
        catalog=_CATALOG_V1,
    )
    alert = _observe(
        client,
        issue_token,
        tool_registry_entry_id=tool_id,
        mcp_server_id=server_id,
        fixture_tool_id="tool-read-status",
        catalog=_CATALOG_V2,
    )
    print("\n[AG-T096] unchanged-sibling observation (v2, tool-read-status):")
    print(json.dumps(alert, indent=2))

    assert alert["changed"] is False
    assert alert["trust_downgraded"] is False

    server_response = client.get(
        f"/api/v1/registry/mcp-servers/{server_id}",
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert server_response.status_code == 200
    assert server_response.json()["trust_state"] == "trusted"
