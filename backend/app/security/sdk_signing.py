"""SDK registration HMAC signing (AG-T021's "signed" registration path).

An AI application/agent without an OIDC client-credentials token proves its
request is genuine by HMAC-SHA256-signing it with the shared
`settings.sdk_registration_secret`. This is deliberately a coarser-grained,
lower-trust credential than an OIDC token (see `app.core.config.Settings`'s
docstring on the field): the registration endpoint that consumes a valid
signature never grants it more than "create/update a DRAFT, UNTRUSTED
registry row" (`app.services.sdk_registration_service`), so a leaked shared
secret cannot escalate an entity's governance state on its own.

The signed string is `"<organization_id>.<timestamp>."` followed by the raw
request body bytes - binding the signature to the specific organization
being registered into, the request's freshness, and its exact content, so
none of the three can be altered or replayed against a different context
without invalidating the signature.
"""

from __future__ import annotations

import hmac
import time
from hashlib import sha256

# How far a caller's timestamp may drift from server time (either direction)
# before a signature is rejected as stale/replayed. Generous enough to
# tolerate real clock skew between an external AI application and this
# service, tight enough that a captured request/signature pair is only
# replayable for a few minutes.
MAX_CLOCK_SKEW_SECONDS = 300


class SdkSigningError(ValueError):
    """Raised for any signature that fails to verify - a malformed or
    out-of-window timestamp, or a signature that does not match the
    recomputed one. Deliberately one exception type/message shape for every
    failure mode (never "signature ok but timestamp stale" vs "signature
    plain wrong") so a caller cannot use the error to narrow down a guess."""


def _signing_material(organization_id: str, timestamp: str, body: bytes) -> bytes:
    return f"{organization_id}.{timestamp}.".encode() + body


def compute_signature(secret: str, *, organization_id: str, timestamp: str, body: bytes) -> str:
    """Compute the hex HMAC-SHA256 signature for a registration request.
    Exposed (not just used internally by `verify_signature`) so a test
    suite, and any future first-party SDK, can produce a valid signature
    without re-deriving the signing material format."""
    material = _signing_material(organization_id, timestamp, body)
    return hmac.new(secret.encode(), material, sha256).hexdigest()


def verify_signature(
    secret: str,
    *,
    organization_id: str,
    timestamp: str,
    body: bytes,
    provided_signature: str,
    now: float | None = None,
) -> None:
    """Verify a registration request's signature and timestamp freshness.

    Raises `SdkSigningError` if: the timestamp is not a valid integer, the
    timestamp is outside `MAX_CLOCK_SKEW_SECONDS` of `now` (replay/staleness
    protection), or the recomputed signature does not match
    `provided_signature` (constant-time compared via `hmac.compare_digest`).
    """
    try:
        timestamp_value = int(timestamp)
    except ValueError as exc:
        raise SdkSigningError("timestamp must be an integer (unix epoch seconds)") from exc

    current_time = time.time() if now is None else now
    if abs(current_time - timestamp_value) > MAX_CLOCK_SKEW_SECONDS:
        raise SdkSigningError(
            f"timestamp is outside the allowed {MAX_CLOCK_SKEW_SECONDS}s clock-skew window"
        )

    expected_signature = compute_signature(
        secret, organization_id=organization_id, timestamp=timestamp, body=body
    )
    if not hmac.compare_digest(expected_signature, provided_signature):
        raise SdkSigningError("signature does not match")


__all__ = ["MAX_CLOCK_SKEW_SECONDS", "SdkSigningError", "compute_signature", "verify_signature"]
