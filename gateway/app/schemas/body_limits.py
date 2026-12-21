"""Bounded request body size enforcement (AG-T026).

Pydantic field bounds (`app/schemas/envelope.py`, `app/schemas/events.py`)
cap individual fields once a request body has already been read and parsed
as JSON - by then, an oversized body has already been fully buffered in
memory. `enforce_max_body_bytes` is the check that runs first, against the
*raw* body bytes, so a request larger than `Settings.gateway_max_body_bytes`
(ADR-0002's bounded-buffer requirement) is rejected before anything tries
to parse it.
"""

from __future__ import annotations

from fastapi import HTTPException, status


class PayloadTooLargeError(HTTPException):
    def __init__(self, body_size: int, max_size: int) -> None:
        super().__init__(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"request body is {body_size} bytes, exceeding the {max_size}-byte limit",
        )


def enforce_max_body_bytes(raw_body: bytes, *, max_body_bytes: int) -> None:
    """Raise `PayloadTooLargeError` (413) if `raw_body` exceeds
    `max_body_bytes`. Checked against the actual byte length of the body
    that was read, not a client-supplied `Content-Length` header - a
    caller can lie about that header, but can't lie about how many bytes
    it actually sent."""
    if len(raw_body) > max_body_bytes:
        raise PayloadTooLargeError(len(raw_body), max_body_bytes)


__all__ = ["PayloadTooLargeError", "enforce_max_body_bytes"]
