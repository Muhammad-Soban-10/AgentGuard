"""Spec §5.6 / §2.4 evidence: the connector contract and its reference
implementation.

The MCP tool-catalog connector is driven through a real `httpx` transport
stub here rather than a mocked method, so the actual HTTP, timeout,
error-status and malformed-JSON paths execute - the ones that matter when a
real MCP server misbehaves.

The properties under test are the ones §2.4 and §5.6 actually demand and
that a stub connector would fail: partial failure is reported rather than
swallowed, the checkpoint makes an unchanged catalog a no-op, provider
shapes are normalized away, a read-only connector refuses actions, and
health never raises.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Generator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.connectors.base import (
    ActionsNotSupportedError,
    CheckpointStrategy,
    CollectionMode,
    Connector,
    ConnectorAction,
    ConnectorContext,
    ConnectorError,
    HealthState,
    PartialFailureBehavior,
)
from app.connectors.mcp.tool_catalog_connector import McpToolCatalogConnector
from app.connectors.registry import CONNECTOR_FACTORIES, build_connector
from app.core.db import get_db
from app.main import app

ORG_ID = "11111111-1111-4111-8111-111111111111"

_CATALOG = [
    {
        "tool_id": "tool-read-status",
        "name": "read_status",
        "description": "Read synthetic system status.",
        "side_effect_class": "read_only",
        "reversible": True,
        "schema": {"type": "object", "properties": {"resource": {"type": "string"}}},
    },
    {
        "tool_id": "tool-update-tag",
        "name": "update_fixture_tag",
        "description": "Update a tag in the synthetic fixture sandbox.",
        "side_effect_class": "high_risk",
        "reversible": True,
        "schema": {"type": "object", "properties": {"tag": {"type": "string"}}},
    },
]


def _context(**settings: object) -> ConnectorContext:
    base: dict[str, object] = {
        "base_url": "http://fixture-server:8081",
        "catalog_path": "/mcp/tool_catalog_v1.json",
    }
    base.update(settings)
    return ConnectorContext(organization_id=ORG_ID, settings=base)


def _connector_returning(payload: object, *, status_code: int = 200) -> McpToolCatalogConnector:
    def handler(_request: httpx.Request) -> httpx.Response:
        if isinstance(payload, str):
            return httpx.Response(status_code, content=payload.encode())
        return httpx.Response(status_code, json=payload)

    return McpToolCatalogConnector(client=httpx.Client(transport=httpx.MockTransport(handler)))


def _connector_raising(exc: Exception) -> McpToolCatalogConnector:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise exc

    return McpToolCatalogConnector(client=httpx.Client(transport=httpx.MockTransport(handler)))


# --- the protocol itself ----------------------------------------------------


def test_the_reference_connector_satisfies_the_protocol() -> None:
    assert isinstance(McpToolCatalogConnector(), Connector)


def test_every_registered_connector_satisfies_the_protocol() -> None:
    """A connector that does not implement the full §5.6 interface must not
    be reachable through the registry at all."""
    for connector_id in CONNECTOR_FACTORIES:
        assert isinstance(build_connector(connector_id), Connector), connector_id


def test_capabilities_declare_every_field_2_4_requires() -> None:
    capabilities = McpToolCatalogConnector().capabilities(_context())

    assert capabilities.scope
    assert capabilities.requested_permissions
    assert capabilities.rate_limit_per_minute is not None
    assert capabilities.data_classes
    assert capabilities.collection_mode is CollectionMode.FULL
    assert capabilities.checkpoint_strategy is CheckpointStrategy.CONTENT_HASH
    assert capabilities.partial_failure_behavior is PartialFailureBehavior.CONTINUE_AND_REPORT
    assert capabilities.revocation_procedure.strip()
    assert capabilities.supports_actions is False


# --- validation -------------------------------------------------------------


def test_validate_config_rejects_a_configuration_with_no_source() -> None:
    result = McpToolCatalogConnector().validate_config(
        ConnectorContext(organization_id=ORG_ID, settings={})
    )
    assert result.valid is False
    assert {issue.field for issue in result.issues} == {"base_url", "catalog_path"}


def test_validate_config_rejects_a_non_http_base_url() -> None:
    result = McpToolCatalogConnector().validate_config(_context(base_url="ftp://elsewhere.test"))
    assert result.valid is False
    assert any(issue.field == "base_url" for issue in result.issues)


def test_validate_config_accepts_a_complete_configuration() -> None:
    assert McpToolCatalogConnector().validate_config(_context()).valid is True


# --- sync -------------------------------------------------------------------


def test_sync_normalizes_provider_field_names_away() -> None:
    """§5.6: "Domain services consume canonical models only and must not
    import provider SDK types." The provider's `tool_id`/`schema` names must
    not survive the boundary."""
    result = _connector_returning(_CATALOG).sync(_context())

    assert result.processed_count == 2
    record = result.records[0]
    assert set(record) == {
        "source_record_id",
        "name",
        "description",
        "side_effect_class",
        "reversible",
        "tool_schema",
    }
    assert "tool_id" not in record
    assert "schema" not in record
    assert record["source_record_id"] == "tool-read-status"


def test_one_malformed_entry_does_not_discard_the_rest_of_the_catalog() -> None:
    """§2.4's partial-failure behavior: continue and report. The good tool
    still syncs; the bad one produces a named error rather than vanishing."""
    catalog = [*_CATALOG, {"tool_id": "broken", "name": "no_schema"}]

    result = _connector_returning(catalog).sync(_context())

    assert result.processed_count == 2
    assert len(result.errors) == 1
    assert result.errors[0].source_record_id == "broken"
    assert result.errors[0].code == "malformed_tool_entry"
    assert result.partial is True


def test_resyncing_an_unchanged_catalog_is_a_no_op() -> None:
    connector = _connector_returning(_CATALOG)
    first = connector.sync(_context())
    assert first.checkpoint

    second = connector.sync(_context(), first.checkpoint)

    assert second.processed_count == 0
    assert second.records == []
    assert second.checkpoint == first.checkpoint


def test_a_changed_catalog_produces_a_different_checkpoint() -> None:
    """The signal AG-T052/AG-T053's capability-change detection is built
    on: the catalog's content hash must move when its content does."""
    unchanged = _connector_returning(_CATALOG).sync(_context()).checkpoint
    changed_catalog = json.loads(json.dumps(_CATALOG))
    changed_catalog[0]["side_effect_class"] = "high_risk"

    changed = _connector_returning(changed_catalog).sync(_context()).checkpoint

    assert unchanged != changed


def test_sync_reports_provider_limitations() -> None:
    result = _connector_returning(_CATALOG).sync(_context())
    assert result.provider_limitations


def test_sync_from_a_local_fixture_file(tmp_path: Path) -> None:
    fixture = tmp_path / "catalog.json"
    fixture.write_text(json.dumps(_CATALOG), encoding="utf-8")

    result = McpToolCatalogConnector().sync(
        ConnectorContext(
            organization_id=ORG_ID,
            settings={"fixture_path": str(fixture), "catalog_path": "unused"},
        )
    )
    assert result.processed_count == 2


# --- failure paths ----------------------------------------------------------


def test_an_http_error_becomes_a_connector_error_with_a_stable_code() -> None:
    connector = _connector_returning({}, status_code=503)
    with pytest.raises(ConnectorError) as exc_info:
        connector.sync(_context())
    assert exc_info.value.code == "connector_http_error"


def test_a_timeout_becomes_a_connector_error_with_a_stable_code() -> None:
    connector = _connector_raising(httpx.TimeoutException("too slow"))
    with pytest.raises(ConnectorError) as exc_info:
        connector.sync(_context())
    assert exc_info.value.code == "connector_timeout"


def test_a_non_array_catalog_is_rejected() -> None:
    with pytest.raises(ConnectorError) as exc_info:
        _connector_returning({"tools": []}).sync(_context())
    assert exc_info.value.code == "malformed_catalog"


def test_health_reports_unavailable_instead_of_raising() -> None:
    """A health check that throws cannot report `unavailable`, which is the
    one thing it exists to say."""
    health = _connector_raising(httpx.ConnectError("refused")).health(_context())
    assert health.state is HealthState.UNAVAILABLE
    assert health.detail


def test_health_reports_healthy_against_a_working_source() -> None:
    health = _connector_returning(_CATALOG).health(_context())
    assert health.state is HealthState.HEALTHY


def test_a_read_only_connector_refuses_to_execute_actions() -> None:
    """§2.6: read-only collection is the default posture. A connector that
    has not declared `supports_actions` must refuse, not silently no-op."""
    with pytest.raises(ActionsNotSupportedError):
        McpToolCatalogConnector().execute_action(
            _context(), ConnectorAction(action_type="update_tag")
        )


# --- HTTP surface -----------------------------------------------------------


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
    return {"Authorization": f"Bearer {issue_token(roles=roles, organization_id=ORG_ID)}"}


def test_connector_administration_requires_connector_admin(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    assert (
        client.get(
            "/api/v1/connectors", headers=_headers(issue_token, roles=["analyst"])
        ).status_code
        == 403
    )
    assert (
        client.get("/api/v1/connectors", headers=_headers(issue_token, roles=["admin"])).status_code
        == 200
    )


def test_capabilities_are_served_over_http(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.get(
        "/api/v1/connectors/mcp.tool_catalog/capabilities",
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["connector_id"] == "mcp.tool_catalog"
    assert body["supports_actions"] is False


def test_an_unknown_connector_is_a_404(client: TestClient, issue_token: Callable[..., str]) -> None:
    response = client.get(
        "/api/v1/connectors/does.not.exist/capabilities",
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_validate_endpoint_reports_configuration_issues(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        "/api/v1/connectors/mcp.tool_catalog/validate",
        json={"settings": {}},
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 200
    assert response.json()["valid"] is False
