"""Generic JSON/CSV registry import (AG-T020; ADR-0001's
`app/services/<module>_service.py`).

Normalizes rows from an approved registry fixture (a JSON array of row
objects, or CSV text with a header row) into any of the seven registry
entity types, and records a per-row success/failure so one malformed row
does not abort the whole batch (the "report partial failures" evidence).

Idempotency ("retry/deduplication" evidence): every row must carry an
`external_id` (or `id`) field, which combines with a caller-supplied
`source_namespace` into a `source_record_id` via AG-T011's
`build_source_alias`. A row whose `source_record_id` already exists in this
organization *updates* that row instead of creating a duplicate - so
re-running the exact same import file twice is a safe no-op the second
time, and retrying an import after a partial failure never double-creates
the rows that already succeeded.
"""

from __future__ import annotations

import csv
import io
import json
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.core.identifiers import build_source_alias
from app.core.org_scope import OrganizationScope
from app.repositories.base import OrganizationScopedRepository
from app.repositories.registry_repository import (
    AgentRegistryRepository,
    AISystemRepository,
    DataSourceRegistryRepository,
    McpServerRegistryRepository,
    MemoryStoreRegistryRepository,
    ModelRegistryRepository,
    ToolRegistryRepository,
)
from app.schemas.registry import (
    AgentRegistryEntryCreate,
    AISystemCreate,
    DataSourceRegistryEntryCreate,
    McpServerRegistryEntryCreate,
    MemoryStoreRegistryEntryCreate,
    ModelRegistryEntryCreate,
    ToolRegistryEntryCreate,
)


class RegistryImportError(ValueError):
    """Raised for a batch-level problem (an unknown entity_type, or
    JSON/CSV text that does not parse at all) - distinct from a single bad
    row, which is reported in `ImportResult.failed` rather than raised."""


@dataclass(slots=True)
class ImportFailure:
    row_index: int
    error: str


@dataclass(slots=True)
class ImportResult:
    created: list[uuid.UUID] = field(default_factory=list)
    updated: list[uuid.UUID] = field(default_factory=list)
    failed: list[ImportFailure] = field(default_factory=list)


@dataclass(slots=True, frozen=True)
class _ImportHandler:
    create_schema: type[BaseModel]
    repository_cls: type[OrganizationScopedRepository[Any]]


# One handler per importable entity type. `tool_registry_entry` is
# deliberately included even though its Create schema wants a nested
# `tool_schema` object (naturally a JSON-import-only shape) - CSV rows for
# it will simply fail per-row schema validation, reported like any other
# malformed row rather than special-cased away.
_HANDLERS: dict[str, _ImportHandler] = {
    "ai_system": _ImportHandler(AISystemCreate, AISystemRepository),
    "model_registry_entry": _ImportHandler(ModelRegistryEntryCreate, ModelRegistryRepository),
    "agent_registry_entry": _ImportHandler(AgentRegistryEntryCreate, AgentRegistryRepository),
    "data_source_registry_entry": _ImportHandler(
        DataSourceRegistryEntryCreate, DataSourceRegistryRepository
    ),
    "memory_store_registry_entry": _ImportHandler(
        MemoryStoreRegistryEntryCreate, MemoryStoreRegistryRepository
    ),
    "mcp_server_registry_entry": _ImportHandler(
        McpServerRegistryEntryCreate, McpServerRegistryRepository
    ),
    "tool_registry_entry": _ImportHandler(ToolRegistryEntryCreate, ToolRegistryRepository),
}


def _model_kwargs(payload: BaseModel) -> dict[str, object]:
    to_model_kwargs = getattr(payload, "to_model_kwargs", None)
    if callable(to_model_kwargs):
        kwargs: dict[str, object] = to_model_kwargs()
        return kwargs
    return {
        key: (value.value if isinstance(value, Enum) else value)
        for key, value in payload.model_dump().items()
    }


def parse_json_records(text: str) -> list[dict[str, object]]:
    """Parse a JSON import payload: must be a top-level list of row objects."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RegistryImportError(f"invalid JSON: {exc}") from exc
    if not isinstance(data, list):
        raise RegistryImportError("JSON import payload must be a list of row objects")
    return data


def parse_csv_records(text: str) -> list[dict[str, object]]:
    """Parse CSV import text: the first line is a header row, one row object
    per subsequent line."""
    reader = csv.DictReader(io.StringIO(text))
    return [dict(row) for row in reader]


def import_records(
    session: Session,
    scope: OrganizationScope,
    *,
    entity_type: str,
    records: list[dict[str, object]],
) -> ImportResult:
    """Import `records` (already parsed from JSON or CSV) as `entity_type`.
    Every row is attempted independently: a malformed row is recorded in
    `ImportResult.failed` and processing continues with the next row."""
    handler = _HANDLERS.get(entity_type)
    if handler is None:
        allowed = ", ".join(sorted(_HANDLERS))
        raise RegistryImportError(f"entity_type {entity_type!r} must be one of: {allowed}")

    repository = handler.repository_cls(session, scope)
    result = ImportResult()

    for row_index, raw_row in enumerate(records):
        try:
            external_id = raw_row.get("external_id") or raw_row.get("id")
            if not external_id:
                raise RegistryImportError("row is missing an 'external_id' (or 'id') field")
            source_namespace = raw_row.get("source_namespace")
            if not source_namespace:
                raise RegistryImportError("row is missing a 'source_namespace' field")
            source_record_id = build_source_alias(str(source_namespace), str(external_id))

            row_fields = {
                key: value
                for key, value in raw_row.items()
                if key not in ("external_id", "id", "source_namespace")
            }
            payload = handler.create_schema.model_validate(row_fields)
            kwargs = _model_kwargs(payload)
            kwargs["source_record_id"] = source_record_id

            existing = repository.get_by_source_record_id(source_record_id)
            if existing is not None:
                for key, value in kwargs.items():
                    setattr(existing, key, value)
                repository.save(existing)
                result.updated.append(existing.id)
            else:
                instance = repository.model(**kwargs)
                repository.add(instance)
                result.created.append(instance.id)
        except (ValidationError, ValueError) as exc:
            result.failed.append(ImportFailure(row_index=row_index, error=str(exc)))
    return result


__all__ = [
    "ImportFailure",
    "ImportResult",
    "RegistryImportError",
    "import_records",
    "parse_csv_records",
    "parse_json_records",
]
