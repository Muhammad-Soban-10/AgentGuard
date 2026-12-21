"""Generic registry import API schemas (AG-T020)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class RegistryImportRequest(BaseModel):
    entity_type: str
    format: Literal["json", "csv"]
    content: str = Field(
        min_length=1,
        description="JSON: a top-level array of row objects. CSV: header row plus data rows. "
        "Every row must include 'external_id' (or 'id') and 'source_namespace'.",
    )


class RegistryImportFailureRead(BaseModel):
    row_index: int
    error: str


class RegistryImportResultRead(BaseModel):
    created: list[uuid.UUID]
    updated: list[uuid.UUID]
    failed: list[RegistryImportFailureRead]


__all__ = ["RegistryImportFailureRead", "RegistryImportRequest", "RegistryImportResultRead"]
