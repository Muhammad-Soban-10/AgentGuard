"""The connector registry: connector id -> factory.

One explicit table rather than package scanning. A connector is a thing that
reaches outside this system, so which ones exist in a build should be a
reviewable list in source control, not a side effect of what happened to be
importable at start-up.
"""

from __future__ import annotations

from collections.abc import Callable

from app.connectors.base import Connector
from app.connectors.mcp.tool_catalog_connector import (
    CONNECTOR_ID as MCP_TOOL_CATALOG_ID,
)
from app.connectors.mcp.tool_catalog_connector import McpToolCatalogConnector

CONNECTOR_FACTORIES: dict[str, Callable[[], Connector]] = {
    MCP_TOOL_CATALOG_ID: McpToolCatalogConnector,
}


def build_connector(connector_id: str) -> Connector:
    """Construct one connector by id. Raises `KeyError` for an unknown id,
    which the API layer turns into a 404."""
    factory = CONNECTOR_FACTORIES[connector_id]
    return factory()


__all__ = ["CONNECTOR_FACTORIES", "build_connector"]
