"""AG-T036 evidence: segmentation unit tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.prompt_defense.segmentation import PromptSegment, SegmentedPrompt, segment_prompt


def test_a_bare_user_message_produces_exactly_one_user_zoned_segment() -> None:
    result = segment_prompt(user_message="What's the weather today?")

    assert len(result.segments) == 1
    assert result.segments[0].zone == "user"
    assert result.segments[0].label == "user_message"
    assert result.segments[0].content == "What's the weather today?"


def test_every_source_produces_a_segment_in_its_own_zone() -> None:
    result = segment_prompt(
        system_instructions="You are a helpful assistant.",
        developer_instructions="Always cite sources.",
        user_message="Summarize this document.",
        attachments=["attachment content"],
        retrieved_context=["retrieved chunk content"],
    )

    zones = [(s.label, s.zone) for s in result.segments]
    assert zones == [
        ("system_instructions", "system"),
        ("developer_instructions", "developer"),
        ("user_message", "user"),
        ("attachment:0", "data"),
        ("retrieved:0", "retrieved"),
    ]


def test_segments_are_ordered_authority_first_system_developer_user_attachments_retrieved() -> None:
    result = segment_prompt(
        system_instructions="sys",
        developer_instructions="dev",
        user_message="usr",
        attachments=["att"],
        retrieved_context=["ret"],
    )

    assert [s.zone for s in result.segments] == [
        "system",
        "developer",
        "user",
        "data",
        "retrieved",
    ]


def test_absent_optional_sources_produce_no_segment() -> None:
    result = segment_prompt(user_message="just a message")

    assert result.segments_in_zone("system") == []
    assert result.segments_in_zone("developer") == []
    assert result.segments_in_zone("data") == []
    assert result.segments_in_zone("retrieved") == []


def test_empty_string_optional_sources_produce_no_segment() -> None:
    result = segment_prompt(system_instructions="", developer_instructions="", user_message="hi")

    assert len(result.segments) == 1
    assert result.segments[0].zone == "user"


def test_multiple_attachments_each_get_their_own_labeled_segment() -> None:
    result = segment_prompt(
        user_message="hi", attachments=["first attachment", "second attachment"]
    )

    data_segments = result.segments_in_zone("data")
    assert [s.label for s in data_segments] == ["attachment:0", "attachment:1"]
    assert data_segments[0].content == "first attachment"
    assert data_segments[1].content == "second attachment"


def test_multiple_retrieved_chunks_each_get_their_own_labeled_segment() -> None:
    result = segment_prompt(
        user_message="hi", retrieved_context=["chunk one", "chunk two", "chunk three"]
    )

    retrieved_segments = result.segments_in_zone("retrieved")
    assert [s.label for s in retrieved_segments] == [
        "retrieved:0",
        "retrieved:1",
        "retrieved:2",
    ]


def test_empty_attachment_or_retrieved_entries_are_skipped_but_indices_still_advance() -> None:
    """A blank entry in the list produces no segment - but later, non-blank
    entries still keep their original positional label, so a label always
    identifies the same input position regardless of which earlier entries
    were blank."""
    result = segment_prompt(user_message="hi", attachments=["", "real content"])

    data_segments = result.segments_in_zone("data")
    assert len(data_segments) == 1
    assert data_segments[0].label == "attachment:1"
    assert data_segments[0].content == "real content"


def test_too_many_attachments_is_rejected() -> None:
    with pytest.raises(ValueError, match="too many attachments"):
        segment_prompt(user_message="hi", attachments=["x"] * 51)


def test_too_many_retrieved_chunks_is_rejected() -> None:
    with pytest.raises(ValueError, match="too many retrieved context chunks"):
        segment_prompt(user_message="hi", retrieved_context=["x"] * 51)


def test_oversized_content_is_rejected() -> None:
    with pytest.raises(ValidationError):
        segment_prompt(user_message="x" * 32_001)


# --- SegmentedPrompt.combined_trust_zone ---


def test_combined_trust_zone_of_only_system_and_user_content_is_user() -> None:
    result = segment_prompt(system_instructions="sys", user_message="usr")
    assert result.combined_trust_zone() == "user"


def test_combined_trust_zone_degrades_to_retrieved_when_retrieved_content_is_present() -> None:
    result = segment_prompt(
        system_instructions="sys", user_message="usr", retrieved_context=["chunk"]
    )
    assert result.combined_trust_zone() == "retrieved"


def test_combined_trust_zone_degrades_to_data_when_an_attachment_is_present() -> None:
    result = segment_prompt(system_instructions="sys", user_message="usr", attachments=["file"])
    assert result.combined_trust_zone() == "data"


def test_combined_trust_zone_of_an_empty_segmented_prompt_raises() -> None:
    with pytest.raises(ValueError, match="empty prompt"):
        SegmentedPrompt(segments=[]).combined_trust_zone()


# --- schema strictness ---


def test_prompt_segment_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        PromptSegment.model_validate({"zone": "user", "label": "x", "content": "y", "extra": 1})


def test_prompt_segment_rejects_an_unknown_zone() -> None:
    with pytest.raises(ValidationError):
        PromptSegment.model_validate({"zone": "admin", "label": "x", "content": "y"})
