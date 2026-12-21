"""AG-T035 evidence: trust-zone schema tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.prompt_defense.trust_zones import (
    DEFAULT_EVENT_TRUST_ZONE,
    PROMPT_TRUST_ZONES,
    TRUST_ZONE_PRECEDENCE,
    TrustLabeledContent,
    authority_rank,
    combine,
    default_trust_zone_for_event,
    higher_authority,
    is_untrusted_content_zone,
)

# --- the six canonical labels exist and are exactly these six ---


def test_the_six_canonical_trust_zones_are_declared() -> None:
    assert {
        "system",
        "developer",
        "user",
        "retrieved",
        "tool_output",
        "data",
    } == PROMPT_TRUST_ZONES


def test_precedence_tuple_contains_every_zone_exactly_once() -> None:
    assert len(TRUST_ZONE_PRECEDENCE) == len(PROMPT_TRUST_ZONES)
    assert set(TRUST_ZONE_PRECEDENCE) == PROMPT_TRUST_ZONES


# --- authority precedence: system > developer > user > retrieved > tool_output > data ---


def test_system_outranks_every_other_zone() -> None:
    for zone in PROMPT_TRUST_ZONES - {"system"}:
        assert authority_rank("system") < authority_rank(zone)


def test_data_is_the_lowest_authority_zone() -> None:
    for zone in PROMPT_TRUST_ZONES - {"data"}:
        assert authority_rank("data") > authority_rank(zone)


@pytest.mark.parametrize(
    ("higher", "lower"),
    [
        ("system", "developer"),
        ("developer", "user"),
        ("user", "retrieved"),
        ("retrieved", "tool_output"),
        ("tool_output", "data"),
    ],
)
def test_declared_ordering_is_strictly_decreasing_in_authority(higher: str, lower: str) -> None:
    assert authority_rank(higher) < authority_rank(lower)  # type: ignore[arg-type]


def test_higher_authority_picks_the_greater_authority_zone() -> None:
    assert higher_authority("user", "tool_output") == "user"
    assert higher_authority("tool_output", "user") == "user"


def test_higher_authority_is_reflexive_for_equal_zones() -> None:
    assert higher_authority("developer", "developer") == "developer"


# --- untrusted-content classification ---


def test_retrieved_tool_output_and_data_are_untrusted_content_zones() -> None:
    assert is_untrusted_content_zone("retrieved") is True
    assert is_untrusted_content_zone("tool_output") is True
    assert is_untrusted_content_zone("data") is True


def test_system_developer_and_user_are_not_untrusted_content_zones() -> None:
    assert is_untrusted_content_zone("system") is False
    assert is_untrusted_content_zone("developer") is False
    assert is_untrusted_content_zone("user") is False


# --- trust composition: combine() always degrades to the least-trusted input ---


def test_combine_of_a_single_zone_is_that_zone() -> None:
    assert combine(["user"]) == "user"


def test_combine_degrades_to_the_least_trusted_zone_present() -> None:
    assert combine(["system", "user", "data"]) == "data"
    assert combine(["system", "developer"]) == "developer"


def test_combine_order_of_inputs_does_not_matter() -> None:
    assert combine(["data", "system"]) == combine(["system", "data"])


def test_combine_never_upgrades_above_the_least_trusted_ingredient() -> None:
    # Mixing trusted system text with untrusted retrieved content must never
    # produce anything more trusted than "retrieved" - the whole point of
    # the taint rule.
    result = combine(["system", "retrieved"])
    assert authority_rank(result) >= authority_rank("retrieved")


def test_combine_rejects_an_empty_list() -> None:
    with pytest.raises(ValueError, match="at least one"):
        combine([])


# --- default event -> trust zone mapping ---


def test_prompt_events_default_to_user_trust() -> None:
    assert default_trust_zone_for_event("prompt") == "user"


def test_context_events_default_to_retrieved_trust() -> None:
    assert default_trust_zone_for_event("context") == "retrieved"


def test_tool_result_events_default_to_tool_output_trust() -> None:
    assert default_trust_zone_for_event("tool_result") == "tool_output"


def test_output_events_have_no_input_trust_zone() -> None:
    assert default_trust_zone_for_event("output") is None


def test_every_mapped_event_type_is_a_real_gateway_trust_zone() -> None:
    for zone in DEFAULT_EVENT_TRUST_ZONE.values():
        assert zone in PROMPT_TRUST_ZONES


# --- TrustLabeledContent schema ---


def test_trust_labeled_content_accepts_a_valid_zone_and_content() -> None:
    labeled = TrustLabeledContent(zone="retrieved", content="the sky is blue")
    assert labeled.zone == "retrieved"
    assert labeled.content == "the sky is blue"


def test_trust_labeled_content_rejects_an_unknown_zone() -> None:
    with pytest.raises(ValidationError):
        TrustLabeledContent.model_validate({"zone": "admin", "content": "x"})


def test_trust_labeled_content_rejects_empty_content() -> None:
    with pytest.raises(ValidationError):
        TrustLabeledContent(zone="user", content="")


def test_trust_labeled_content_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        TrustLabeledContent.model_validate({"zone": "user", "content": "hi", "trusted": True})
