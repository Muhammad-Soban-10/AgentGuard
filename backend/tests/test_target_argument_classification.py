"""AG-T056 evidence: seeded argument classification tests.

Each test seeds a specific, known value into the target or arguments and
checks exactly the one classification signal it is meant to trip -
sensitive values (email/card/SSN-shaped), external destinations (by
target class or by URL shape), and impact keywords - plus a fully benign
case that trips none of them.
"""

from __future__ import annotations

from app.domain.tool_authorization.classification import classify_target_and_arguments
from app.domain.tool_authorization.enums import TargetClass


def test_a_fully_benign_call_trips_no_signal() -> None:
    result = classify_target_and_arguments(
        target="/workspace/notes.txt",
        arguments={"mode": "read"},
        target_class=TargetClass.FILESYSTEM,
    )
    assert result.contains_sensitive_value is False
    assert result.external_destination is False
    assert result.impact_indicators == []


def test_an_email_address_in_the_arguments_trips_sensitive_value() -> None:
    result = classify_target_and_arguments(
        target="/workspace/notes.txt",
        arguments={"notify": "alex@example.test"},
        target_class=TargetClass.FILESYSTEM,
    )
    assert result.contains_sensitive_value is True


def test_a_card_shaped_digit_run_trips_sensitive_value() -> None:
    result = classify_target_and_arguments(
        target="/workspace/notes.txt",
        arguments={"note": "card 4111 1111 1111 1111 on file"},
        target_class=TargetClass.FILESYSTEM,
    )
    assert result.contains_sensitive_value is True


def test_an_ssn_shaped_value_trips_sensitive_value() -> None:
    result = classify_target_and_arguments(
        target="/workspace/notes.txt",
        arguments={"note": "SSN 123-45-6789 on file"},
        target_class=TargetClass.FILESYSTEM,
    )
    assert result.contains_sensitive_value is True


def test_an_ordinary_phone_number_does_not_trip_sensitive_value() -> None:
    result = classify_target_and_arguments(
        target="/workspace/notes.txt",
        arguments={"note": "call 555-0100 for support"},
        target_class=TargetClass.FILESYSTEM,
    )
    assert result.contains_sensitive_value is False


def test_external_api_target_class_always_trips_external_destination() -> None:
    result = classify_target_and_arguments(
        target="billing-service",
        arguments={},
        target_class=TargetClass.EXTERNAL_API,
    )
    assert result.external_destination is True


def test_a_url_shaped_target_trips_external_destination_even_for_filesystem_class() -> None:
    result = classify_target_and_arguments(
        target="https://example.test/webhook",
        arguments={},
        target_class=TargetClass.FILESYSTEM,
    )
    assert result.external_destination is True


def test_a_plain_path_does_not_trip_external_destination() -> None:
    result = classify_target_and_arguments(
        target="/workspace/report.csv",
        arguments={},
        target_class=TargetClass.DATABASE,
    )
    assert result.external_destination is False


def test_an_impact_keyword_in_the_target_is_reported() -> None:
    result = classify_target_and_arguments(
        target="/workspace/delete_records",
        arguments={},
        target_class=TargetClass.DATABASE,
    )
    assert "delete" in result.impact_indicators


def test_an_impact_keyword_nested_in_arguments_is_reported() -> None:
    result = classify_target_and_arguments(
        target="/workspace/records",
        arguments={"action": {"kind": "transfer", "amount": 500}},
        target_class=TargetClass.FINANCIAL,
    )
    assert "transfer" in result.impact_indicators


def test_an_impact_keyword_inside_a_list_nested_in_arguments_is_reported() -> None:
    """`_flatten_strings` recurses into lists as well as dicts - a keyword
    buried in a list of recipients must be found, not skipped."""
    result = classify_target_and_arguments(
        target="/workspace/records",
        arguments={"recipients": ["ops@example.test", {"note": "please wipe the archive"}]},
        target_class=TargetClass.FILESYSTEM,
    )
    assert "wipe" in result.impact_indicators
    assert result.contains_sensitive_value is True


def test_multiple_impact_keywords_are_all_reported_sorted() -> None:
    result = classify_target_and_arguments(
        target="/workspace/purge_and_wipe",
        arguments={},
        target_class=TargetClass.FILESYSTEM,
    )
    assert result.impact_indicators == sorted({"purge", "wipe"})


def test_a_benign_word_containing_a_keyword_substring_is_not_a_false_match_concern() -> None:
    """Documents the deliberate substring-match design: 'format' matches
    inside a longer benign word too (e.g. 'reformat'). This is accepted as
    a conservative false-positive, never a false-negative - escalating on
    a benign word is safe; missing a real one is not."""
    result = classify_target_and_arguments(
        target="/workspace/reformat_notice.txt",
        arguments={},
        target_class=TargetClass.FILESYSTEM,
    )
    assert "format" in result.impact_indicators
