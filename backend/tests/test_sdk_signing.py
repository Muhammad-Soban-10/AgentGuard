"""AG-T021 evidence: HMAC signing/verification for the SDK registration
endpoint's "signed" auth path - valid signatures, tampered content, and
replay/staleness protection via the timestamp window."""

from __future__ import annotations

import pytest

from app.security.sdk_signing import (
    MAX_CLOCK_SKEW_SECONDS,
    SdkSigningError,
    compute_signature,
    verify_signature,
)

SECRET = "test-sdk-secret"
ORG_ID = "11111111-1111-4111-8111-111111111111"
BODY = b'{"entity_type": "ai_system"}'


def test_a_correctly_computed_signature_verifies() -> None:
    timestamp = "1000000000"
    signature = compute_signature(SECRET, organization_id=ORG_ID, timestamp=timestamp, body=BODY)
    verify_signature(
        SECRET,
        organization_id=ORG_ID,
        timestamp=timestamp,
        body=BODY,
        provided_signature=signature,
        now=1000000000.0,
    )  # does not raise


def test_a_tampered_body_fails_verification() -> None:
    timestamp = "1000000000"
    signature = compute_signature(SECRET, organization_id=ORG_ID, timestamp=timestamp, body=BODY)
    with pytest.raises(SdkSigningError):
        verify_signature(
            SECRET,
            organization_id=ORG_ID,
            timestamp=timestamp,
            body=b'{"entity_type": "agent_registry_entry"}',
            provided_signature=signature,
            now=1000000000.0,
        )


def test_a_tampered_organization_id_fails_verification() -> None:
    timestamp = "1000000000"
    signature = compute_signature(SECRET, organization_id=ORG_ID, timestamp=timestamp, body=BODY)
    with pytest.raises(SdkSigningError):
        verify_signature(
            SECRET,
            organization_id="22222222-2222-4222-8222-222222222222",
            timestamp=timestamp,
            body=BODY,
            provided_signature=signature,
            now=1000000000.0,
        )


def test_the_wrong_secret_fails_verification() -> None:
    timestamp = "1000000000"
    signature = compute_signature(SECRET, organization_id=ORG_ID, timestamp=timestamp, body=BODY)
    with pytest.raises(SdkSigningError):
        verify_signature(
            "a-different-secret",
            organization_id=ORG_ID,
            timestamp=timestamp,
            body=BODY,
            provided_signature=signature,
            now=1000000000.0,
        )


def test_a_stale_timestamp_beyond_the_skew_window_is_rejected() -> None:
    timestamp = "1000000000"
    signature = compute_signature(SECRET, organization_id=ORG_ID, timestamp=timestamp, body=BODY)
    with pytest.raises(SdkSigningError):
        verify_signature(
            SECRET,
            organization_id=ORG_ID,
            timestamp=timestamp,
            body=BODY,
            provided_signature=signature,
            now=1000000000.0 + MAX_CLOCK_SKEW_SECONDS + 1,
        )


def test_a_future_timestamp_beyond_the_skew_window_is_rejected() -> None:
    timestamp = "1000000000"
    signature = compute_signature(SECRET, organization_id=ORG_ID, timestamp=timestamp, body=BODY)
    with pytest.raises(SdkSigningError):
        verify_signature(
            SECRET,
            organization_id=ORG_ID,
            timestamp=timestamp,
            body=BODY,
            provided_signature=signature,
            now=1000000000.0 - MAX_CLOCK_SKEW_SECONDS - 1,
        )


def test_a_timestamp_at_the_edge_of_the_skew_window_is_accepted() -> None:
    timestamp = "1000000000"
    signature = compute_signature(SECRET, organization_id=ORG_ID, timestamp=timestamp, body=BODY)
    verify_signature(
        SECRET,
        organization_id=ORG_ID,
        timestamp=timestamp,
        body=BODY,
        provided_signature=signature,
        now=1000000000.0 + MAX_CLOCK_SKEW_SECONDS,
    )  # does not raise


def test_a_non_integer_timestamp_is_rejected() -> None:
    with pytest.raises(SdkSigningError):
        verify_signature(
            SECRET,
            organization_id=ORG_ID,
            timestamp="not-a-number",
            body=BODY,
            provided_signature="irrelevant",
            now=1000000000.0,
        )
