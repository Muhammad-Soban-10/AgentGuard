"""Memory/Multi-Agent Security vocabulary (AG-T061-T065; spec module 8,
ADR-0001)."""

from __future__ import annotations

from enum import StrEnum


class MemoryTier(StrEnum):
    """A compartment's isolation tier (AG-T061). `SHORT_TERM`/`LONG_TERM`
    compartments are scoped to the single task they were created for
    (`app.domain.memory_security.isolation`); `SHARED` is the one tier
    deliberately readable across tasks within the same organization -
    that is what "shared memory" means."""

    SHORT_TERM = "short_term"
    LONG_TERM = "long_term"
    SHARED = "shared"


class MemoryOperation(StrEnum):
    """Which side of a memory access a `MemoryProvenanceRecord` (AG-T062)
    documents."""

    READ = "read"
    WRITE = "write"


__all__ = ["MemoryOperation", "MemoryTier"]
