"""Upstream model client fixture (AG-T027, streaming added in AG-T028).

`Settings.fixture_rag_base_url`/`fixture_mcp_base_url` (AG-T004) already
name a stand-in fixture server for RAG/MCP traffic; `FixtureUpstreamModelClient`
is the same idea applied to the model call itself - a deterministic,
network-free stand-in for "the synchronous proxy fixture" AG-T027 asks for,
so the pre/post hook wiring around it can be tested without a real model
integration (out of scope here; the interception point is what matters).
`UpstreamModelClient` is a `Protocol` so a real HTTP-backed implementation
can be substituted later without touching `proxy_service.py`.

`stream` is the streaming counterpart AG-T028 needs: a representative
upstream model call rarely arrives as one atomic string - it arrives as a
sequence of chunks over time, and the gateway must be able to intercept,
buffer-bound and finally validate that sequence without ever blocking on
the *whole* response first (ADR-0002).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol

# Small enough that tests exercising the buffer-bound and cancellation
# paths only need a handful of chunks, not a huge string, to demonstrate
# both behaviors.
_DEFAULT_CHUNK_SIZE = 8


class UpstreamModelClient(Protocol):
    async def complete(self, prompt: str) -> str: ...

    def stream(self, prompt: str) -> AsyncIterator[str]: ...


class FixtureUpstreamModelClient:
    """Never makes a real network call - echoes back a deterministic,
    clearly-marked fixture response derived from the prompt (in one shot
    via `complete`, or split into fixed-size chunks via `stream`), so tests
    can assert on it without depending on any real model's behavior."""

    def __init__(self, *, chunk_size: int = _DEFAULT_CHUNK_SIZE) -> None:
        self._chunk_size = chunk_size

    async def complete(self, prompt: str) -> str:
        return f"[fixture-upstream-response] {prompt}"

    async def stream(self, prompt: str) -> AsyncIterator[str]:
        response = await self.complete(prompt)
        for start in range(0, len(response), self._chunk_size):
            yield response[start : start + self._chunk_size]


__all__ = ["FixtureUpstreamModelClient", "UpstreamModelClient"]
