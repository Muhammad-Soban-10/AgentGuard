"""MCP tool-catalog connector (spec §5.6, §2.4; §12.4's "representative
connector/import works and provider limitations are documented").

This is the reference implementation of the `Connector` protocol: it reads
an MCP server's tool catalog and returns canonical registry records. It is
deliberately the *emulated* connector the specification explicitly permits
("at least one real or approved emulated connector"), pointed at the
synthetic catalog `docker-compose.yml`'s `fixture-server` already serves
from `fixtures/mcp/` - no real MCP server, and no provider credentials, are
needed to exercise every code path here.

What makes it a genuine connector rather than a stub:

- It fetches over real HTTP (`httpx`) when given a base URL, with a bounded
  timeout, and falls back to a local fixture path only when explicitly
  configured to - so the network, timeout and transport-error paths are the
  ones that actually run in the compose stack and in CI.
- It **normalizes** - the provider's `tool_id`/`schema` shape never leaves
  this module; callers receive the canonical field names the tool registry
  uses, which is the §5.6 rule that domain services consume canonical
  models only.
- It reports partial failure per §2.4 rather than aborting: one malformed
  tool entry produces one `SyncError` and the remaining tools still sync.
- Its checkpoint is a content hash of the catalog, so an unchanged catalog
  is a no-op resync - which is precisely the signal AG-T052/AG-T053's
  capability-change detection is built on.

Read-only by construction: `supports_actions` is False and `execute_action`
refuses. A catalog connector has no business performing actions, and §2.6
makes read-only the default posture.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.connectors.base import (
    ActionResult,
    ActionsNotSupportedError,
    CapabilitySet,
    CheckpointStrategy,
    CollectionMode,
    ConnectorAction,
    ConnectorContext,
    ConnectorError,
    ConnectorHealth,
    HealthState,
    PartialFailureBehavior,
    SyncError,
    SyncResult,
    ValidationIssue,
    ValidationResult,
)

CONNECTOR_ID = "mcp.tool_catalog"

#: Bounded so a hung MCP server degrades this connector only, never the API
#: process that called it (§9.4: "connector outages degrade only the
#: affected connector").
DEFAULT_TIMEOUT_SECONDS = 5.0

#: The provider's own field names, listed once so the normalization below is
#: reviewable against the fixture without reading the parsing code.
_REQUIRED_TOOL_FIELDS = ("tool_id", "name", "side_effect_class", "schema")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _catalog_digest(payload: list[dict[str, Any]]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class McpToolCatalogConnector:
    """Satisfies `app.connectors.base.Connector` structurally."""

    def __init__(self, *, client: httpx.Client | None = None) -> None:
        # An injected client is what lets a test drive this against a
        # transport stub without monkeypatching httpx globally; when none is
        # given the connector owns its client and `close()` disposes of it.
        self._client = client
        self._owns_client = client is None
        self._last_success_at: datetime | None = None

    # --- contract ----------------------------------------------------------

    def validate_config(self, context: ConnectorContext) -> ValidationResult:
        issues: list[ValidationIssue] = []
        base_url = context.settings.get("base_url")
        fixture_path = context.settings.get("fixture_path")
        if not base_url and not fixture_path:
            issues.append(
                ValidationIssue(
                    field="base_url",
                    reason=(
                        "either base_url (HTTP catalog) or fixture_path (local file) is required"
                    ),
                )
            )
        if base_url is not None and not isinstance(base_url, str):
            issues.append(ValidationIssue(field="base_url", reason="base_url must be a string"))
        elif isinstance(base_url, str) and not base_url.startswith(("http://", "https://")):
            issues.append(
                ValidationIssue(field="base_url", reason="base_url must be an http(s) URL")
            )
        if not context.settings.get("catalog_path"):
            issues.append(
                ValidationIssue(
                    field="catalog_path",
                    reason="catalog_path (e.g. /mcp/tool_catalog_v1.json) is required",
                )
            )
        return ValidationResult(valid=not issues, issues=issues)

    def capabilities(self, _context: ConnectorContext) -> CapabilitySet:
        return CapabilitySet(
            connector_id=CONNECTOR_ID,
            display_name="MCP tool catalog",
            scope=["mcp:tools:list"],
            requested_permissions=["mcp.catalog.read"],
            # The fixture server has no published rate limit; a real MCP
            # server would. 60/min is this connector's own self-imposed
            # ceiling so a misconfigured schedule cannot hammer a source.
            rate_limit_per_minute=60,
            data_classes=["tool_metadata", "tool_schema"],
            collection_mode=CollectionMode.FULL,
            checkpoint_strategy=CheckpointStrategy.CONTENT_HASH,
            partial_failure_behavior=PartialFailureBehavior.CONTINUE_AND_REPORT,
            revocation_procedure=(
                "Remove the MCP server's registry entry (trust_state -> revoked) and delete "
                "this connector's secret reference; the connector holds no long-lived session "
                "of its own."
            ),
            supports_actions=False,
        )

    def health(self, context: ConnectorContext) -> ConnectorHealth:
        """Never raises: a health check that throws cannot report
        `unavailable`, which is the one thing it exists to say."""
        try:
            self._fetch_catalog(context)
        except ConnectorError as exc:
            return ConnectorHealth(
                state=HealthState.UNAVAILABLE,
                checked_at=_utcnow(),
                detail=exc.message,
                last_success_at=self._last_success_at,
            )
        return ConnectorHealth(
            state=HealthState.HEALTHY,
            checked_at=_utcnow(),
            last_success_at=self._last_success_at,
        )

    def sync(self, context: ConnectorContext, checkpoint: str | None = None) -> SyncResult:
        attempted_at = _utcnow()
        raw = self._fetch_catalog(context)
        digest = _catalog_digest(raw)

        if checkpoint is not None and checkpoint == digest:
            # Unchanged catalog: report zero processed records rather than
            # re-emitting every tool, so a caller can distinguish "nothing
            # changed" from "everything changed".
            self._last_success_at = _utcnow()
            return SyncResult(
                records=[],
                processed_count=0,
                checkpoint=digest,
                attempted_at=attempted_at,
                succeeded_at=self._last_success_at,
                provider_limitations=self._provider_limitations(),
            )

        records: list[dict[str, Any]] = []
        errors: list[SyncError] = []
        for index, entry in enumerate(raw):
            try:
                records.append(self._normalize_tool(entry))
            except ValueError as exc:
                # One malformed entry must not discard the rest of a valid
                # catalog, and must not vanish silently either.
                errors.append(
                    SyncError(
                        source_record_id=str(entry.get("tool_id") or f"index:{index}"),
                        code="malformed_tool_entry",
                        message=str(exc),
                    )
                )

        self._last_success_at = _utcnow()
        return SyncResult(
            records=records,
            processed_count=len(records),
            errors=errors,
            checkpoint=digest,
            attempted_at=attempted_at,
            succeeded_at=self._last_success_at,
            provider_limitations=self._provider_limitations(),
        )

    def execute_action(
        self,
        _context: ConnectorContext,
        _action: ConnectorAction,
        idempotency_key: str | None = None,
    ) -> ActionResult:
        raise ActionsNotSupportedError(CONNECTOR_ID)

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    # --- internals ---------------------------------------------------------

    @staticmethod
    def _provider_limitations() -> list[str]:
        return [
            "The MCP tool-catalog endpoint returns a full catalog only; there is no "
            "server-side incremental or delta mode, so every changed sync re-reads everything.",
            "Catalog entries carry no server-side modification timestamp, so change detection "
            "relies on this connector's own content hash rather than the source's own metadata.",
        ]

    @staticmethod
    def _normalize_tool(entry: dict[str, Any]) -> dict[str, Any]:
        """Provider shape -> canonical registry fields.

        `tool_id` becomes `source_record_id` (it is the *source's* id, not
        ours) and `schema` becomes `tool_schema` (matching the registry's
        own field, and avoiding the name `schema`, which shadows a pydantic
        attribute).
        """
        missing = [field for field in _REQUIRED_TOOL_FIELDS if field not in entry]
        if missing:
            raise ValueError(f"tool entry is missing required field(s): {', '.join(missing)}")
        if not isinstance(entry["schema"], dict):
            raise ValueError("tool entry 'schema' must be an object")
        return {
            "source_record_id": str(entry["tool_id"]),
            "name": str(entry["name"]),
            "description": str(entry.get("description") or ""),
            "side_effect_class": str(entry["side_effect_class"]),
            "reversible": bool(entry.get("reversible", False)),
            "tool_schema": entry["schema"],
        }

    def _fetch_catalog(self, context: ConnectorContext) -> list[dict[str, Any]]:
        catalog_path = str(context.settings.get("catalog_path") or "")
        fixture_path = context.settings.get("fixture_path")
        base_url = context.settings.get("base_url")

        if base_url:
            payload = self._fetch_over_http(str(base_url), catalog_path)
        elif fixture_path:
            payload = self._read_local_fixture(Path(str(fixture_path)))
        else:
            raise ConnectorError(
                "connector_misconfigured",
                "neither base_url nor fixture_path is configured; call validate_config first",
            )

        if not isinstance(payload, list):
            raise ConnectorError(
                "malformed_catalog", "MCP tool catalog must be a JSON array of tool entries"
            )
        return [entry for entry in payload if isinstance(entry, dict)]

    def _fetch_over_http(self, base_url: str, catalog_path: str) -> Any:
        client = self._client
        if client is None:
            client = httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS)
            self._client = client
        url = f"{base_url.rstrip('/')}/{catalog_path.lstrip('/')}"
        try:
            response = client.get(url)
            response.raise_for_status()
            return response.json()
        except httpx.TimeoutException as exc:
            raise ConnectorError(
                "connector_timeout", f"MCP catalog request timed out: {url}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise ConnectorError(
                "connector_http_error",
                f"MCP catalog returned HTTP {exc.response.status_code}",
            ) from exc
        except httpx.HTTPError as exc:
            raise ConnectorError(
                "connector_unreachable", f"MCP catalog is unreachable: {url}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise ConnectorError(
                "malformed_catalog", "MCP catalog response was not valid JSON"
            ) from exc

    @staticmethod
    def _read_local_fixture(path: Path) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ConnectorError(
                "connector_unreachable", f"MCP catalog fixture not found: {path}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise ConnectorError(
                "malformed_catalog", f"MCP catalog fixture is not valid JSON: {path}"
            ) from exc


__all__ = ["CONNECTOR_ID", "DEFAULT_TIMEOUT_SECONDS", "McpToolCatalogConnector"]
