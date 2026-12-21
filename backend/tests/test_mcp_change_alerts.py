"""AG-T053 evidence: changed-tool fixture alert.

Uses the real fixture pair `fixtures/mcp/tool_catalog_v1.json` /
`tool_catalog_v2_changed.json` (AG-T018's own "MCP tool schema change"
fixture, per `fixtures/README.md`) as the actual evidence, not a synthetic
inline schema - the same "use the real fixture, not inline inspiration"
convention `test_rag_ingestion_service.py` established. Between the two
catalog versions, `tool-update-tag`'s schema gains a `destination`
property *and* its description changes, while `tool-read-status` is
byte-for-byte identical - a real "one tool changed, one didn't" fixture
pair. Confirms `evaluate_tool_change_alert` downgrades an approved
(`TRUSTED`) server's trust to `RESTRICTED` ("degraded") when the changed
tool's fingerprint moves, and that the unchanged tool - and a repeated,
unchanged observation - never touch trust at all.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.registry.enums import McpTransport, TrustState
from app.domain.registry.models import McpServerRegistryEntry
from app.repositories.registry_repository import McpServerRegistryRepository
from app.services.mcp_trust_service import evaluate_tool_change_alert

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures" / "mcp"


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _load_tool(filename: str, tool_id: str) -> tuple[dict[str, object], str]:
    catalog = json.loads((FIXTURES_DIR / filename).read_text(encoding="utf-8"))
    tool = next(entry for entry in catalog if entry["tool_id"] == tool_id)
    return tool["schema"], tool["description"]


def _server(
    session: Session, scope: OrganizationScope, trust_state: TrustState
) -> McpServerRegistryEntry:
    return McpServerRegistryRepository(session, scope).add(
        McpServerRegistryEntry(
            name="Internal Tools Server",
            endpoint_reference="https://mcp.internal.example.test",
            transport=McpTransport.HTTP.value,
            owner="team-a@example.test",
            trust_state=trust_state.value,
        )
    )


def test_an_unexpected_schema_change_downgrades_a_trusted_servers_trust(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    server = _server(sqlite_session, scope, TrustState.TRUSTED)
    tool_id = uuid.uuid4()
    v1_schema, v1_description = _load_tool("tool_catalog_v1.json", "tool-update-tag")
    v2_schema, v2_description = _load_tool("tool_catalog_v2_changed.json", "tool-update-tag")
    sqlite_session.commit()

    baseline = evaluate_tool_change_alert(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=v1_schema,
        description=v1_description,
        mcp_server=server,
        changed_by="mcp-monitor",
    )
    assert baseline.changed is False
    assert baseline.trust_downgraded is False
    assert server.trust_state == TrustState.TRUSTED.value

    alert = evaluate_tool_change_alert(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=v2_schema,
        description=v2_description,
        mcp_server=server,
        changed_by="mcp-monitor",
    )

    assert alert.changed is True
    assert alert.trust_downgraded is True
    assert alert.previous_trust_state == TrustState.TRUSTED.value
    assert alert.new_trust_state == TrustState.RESTRICTED.value
    assert server.trust_state == TrustState.RESTRICTED.value


def test_the_unchanged_tool_in_the_same_catalog_pair_never_touches_trust(
    sqlite_session: Session,
) -> None:
    """`tool-read-status` is byte-for-byte identical between the two
    catalog fixture versions - the negative half of the same real fixture
    pair used above."""
    scope = _scope()
    server = _server(sqlite_session, scope, TrustState.TRUSTED)
    tool_id = uuid.uuid4()
    v1_schema, v1_description = _load_tool("tool_catalog_v1.json", "tool-read-status")
    v2_schema, v2_description = _load_tool("tool_catalog_v2_changed.json", "tool-read-status")
    sqlite_session.commit()

    evaluate_tool_change_alert(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=v1_schema,
        description=v1_description,
        mcp_server=server,
        changed_by="mcp-monitor",
    )
    alert = evaluate_tool_change_alert(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=v2_schema,
        description=v2_description,
        mcp_server=server,
        changed_by="mcp-monitor",
    )

    assert alert.changed is False
    assert alert.trust_downgraded is False
    assert server.trust_state == TrustState.TRUSTED.value


def test_a_repeated_identical_observation_never_touches_trust(sqlite_session: Session) -> None:
    scope = _scope()
    server = _server(sqlite_session, scope, TrustState.TRUSTED)
    tool_id = uuid.uuid4()
    v1_schema, v1_description = _load_tool("tool_catalog_v1.json", "tool-update-tag")
    sqlite_session.commit()

    evaluate_tool_change_alert(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=v1_schema,
        description=v1_description,
        mcp_server=server,
        changed_by="mcp-monitor",
    )
    alert = evaluate_tool_change_alert(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=v1_schema,
        description=v1_description,
        mcp_server=server,
        changed_by="mcp-monitor",
    )

    assert alert.changed is False
    assert alert.trust_downgraded is False
    assert server.trust_state == TrustState.TRUSTED.value


def test_a_revoked_servers_trust_is_never_re_downgraded(sqlite_session: Session) -> None:
    """Revocation is terminal (AG-T051): even a genuine capability change
    on an already-revoked server's tool must not attempt an illegal
    transition or raise - it simply reports no further downgrade."""
    scope = _scope()
    server = _server(sqlite_session, scope, TrustState.REVOKED)
    tool_id = uuid.uuid4()
    v1_schema, v1_description = _load_tool("tool_catalog_v1.json", "tool-update-tag")
    v2_schema, v2_description = _load_tool("tool_catalog_v2_changed.json", "tool-update-tag")
    sqlite_session.commit()

    evaluate_tool_change_alert(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=v1_schema,
        description=v1_description,
        mcp_server=server,
        changed_by="mcp-monitor",
    )
    alert = evaluate_tool_change_alert(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=v2_schema,
        description=v2_description,
        mcp_server=server,
        changed_by="mcp-monitor",
    )

    assert alert.changed is True
    assert alert.trust_downgraded is False
    assert server.trust_state == TrustState.REVOKED.value


def test_a_change_with_no_associated_mcp_server_is_recorded_but_nothing_downgrades(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    tool_id = uuid.uuid4()
    v1_schema, v1_description = _load_tool("tool_catalog_v1.json", "tool-update-tag")
    v2_schema, v2_description = _load_tool("tool_catalog_v2_changed.json", "tool-update-tag")

    evaluate_tool_change_alert(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=v1_schema,
        description=v1_description,
        mcp_server=None,
        changed_by="mcp-monitor",
    )
    alert = evaluate_tool_change_alert(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        schema=v2_schema,
        description=v2_description,
        mcp_server=None,
        changed_by="mcp-monitor",
    )

    assert alert.changed is True
    assert alert.trust_downgraded is False
    assert alert.previous_trust_state is None
