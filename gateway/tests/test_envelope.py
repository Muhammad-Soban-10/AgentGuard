"""AG-T023 evidence: JSON schema and property tests for the canonical
gateway request envelope."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.schemas.envelope import GATEWAY_EVENT_TYPES, GatewayEnvelope

# --- JSON schema ---


def test_json_schema_declares_the_required_canonical_fields() -> None:
    schema = GatewayEnvelope.model_json_schema()

    assert set(schema["required"]) == {
        "organization_id",
        "correlation_id",
        "session_id",
        "action_id",
        "event_type",
    }
    assert schema["properties"]["event_type"]["enum"] == list(GATEWAY_EVENT_TYPES)
    # `payload`/`occurred_at` are optional at the envelope level (defaulted)
    # but must still be present as declared properties.
    assert "payload" in schema["properties"]
    assert "occurred_at" in schema["properties"]


def test_json_schema_forbids_additional_properties() -> None:
    schema = GatewayEnvelope.model_json_schema()
    assert schema.get("additionalProperties") is False


# --- property tests ---

_ID_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.:-"
_safe_id = st.text(alphabet=_ID_ALPHABET, min_size=1, max_size=128)

_event_type = st.sampled_from(GATEWAY_EVENT_TYPES)

_json_scalar = st.one_of(st.text(max_size=200), st.integers(), st.booleans(), st.none())
_payload = st.dictionaries(st.text(min_size=1, max_size=40), _json_scalar, max_size=10)


@given(
    organization_id=st.uuids(),
    correlation_id=_safe_id,
    session_id=_safe_id,
    action_id=_safe_id,
    event_type=_event_type,
    payload=_payload,
)
def test_any_well_formed_envelope_round_trips_through_json(
    organization_id: uuid.UUID,
    correlation_id: str,
    session_id: str,
    action_id: str,
    event_type: str,
    payload: dict[str, object],
) -> None:
    envelope = GatewayEnvelope(
        organization_id=organization_id,
        correlation_id=correlation_id,
        session_id=session_id,
        action_id=action_id,
        event_type=event_type,  # type: ignore[arg-type]
        payload=payload,
    )

    round_tripped = GatewayEnvelope.model_validate_json(envelope.model_dump_json())

    assert round_tripped == envelope


_unsafe_id = st.one_of(
    st.just(""),
    st.text(alphabet=_ID_ALPHABET, max_size=50).map(lambda s: s + "\n" + "x"),
    st.text(alphabet=_ID_ALPHABET, max_size=50).map(lambda s: s + "\t" + "x"),
    st.text(alphabet=_ID_ALPHABET, min_size=129, max_size=300),
)


@given(bad_id=_unsafe_id)
def test_ids_with_unsafe_characters_or_empty_are_always_rejected(bad_id: str) -> None:
    with pytest.raises(ValidationError):
        GatewayEnvelope(
            organization_id=uuid.uuid4(),
            correlation_id=bad_id,
            session_id="sess-1",
            action_id="act-1",
            event_type="prompt",
            payload={},
        )


@given(
    bad_event_type=st.text(min_size=1, max_size=20).filter(lambda s: s not in GATEWAY_EVENT_TYPES)
)
def test_event_type_outside_the_canonical_set_is_always_rejected(bad_event_type: str) -> None:
    with pytest.raises(ValidationError):
        GatewayEnvelope(
            organization_id=uuid.uuid4(),
            correlation_id="corr-1",
            session_id="sess-1",
            action_id="act-1",
            event_type=bad_event_type,  # type: ignore[arg-type]
            payload={},
        )


# --- explicit examples (fast, readable failure messages for the common cases) ---


def test_a_minimal_valid_envelope_defaults_occurred_at_and_payload() -> None:
    envelope = GatewayEnvelope(
        organization_id=uuid.uuid4(),
        correlation_id="corr-1",
        session_id="sess-1",
        action_id="act-1",
        event_type="prompt",
    )
    assert envelope.payload == {}
    assert envelope.occurred_at.tzinfo is not None


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        GatewayEnvelope.model_validate(
            {
                "organization_id": str(uuid.uuid4()),
                "correlation_id": "corr-1",
                "session_id": "sess-1",
                "action_id": "act-1",
                "event_type": "prompt",
                "unexpected_field": "nope",
            }
        )


def test_naive_occurred_at_is_rejected() -> None:
    with pytest.raises(ValidationError):
        GatewayEnvelope(
            organization_id=uuid.uuid4(),
            correlation_id="corr-1",
            session_id="sess-1",
            action_id="act-1",
            event_type="prompt",
            occurred_at=datetime(2026, 1, 1),  # naive
        )


def test_timezone_aware_occurred_at_is_accepted() -> None:
    envelope = GatewayEnvelope(
        organization_id=uuid.uuid4(),
        correlation_id="corr-1",
        session_id="sess-1",
        action_id="act-1",
        event_type="prompt",
        occurred_at=datetime.now(UTC) - timedelta(minutes=5),
    )
    assert envelope.occurred_at.tzinfo is not None


def test_too_many_payload_keys_is_rejected() -> None:
    with pytest.raises(ValidationError):
        GatewayEnvelope(
            organization_id=uuid.uuid4(),
            correlation_id="corr-1",
            session_id="sess-1",
            action_id="act-1",
            event_type="prompt",
            payload={f"k{i}": i for i in range(65)},
        )
