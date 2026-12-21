"""AG-T068 evidence: destination decision tests."""

from __future__ import annotations

import pytest

from app.domain.output_validation.destination_policy import evaluate_destination_policy
from app.domain.output_validation.dlp_scan import scan_output_for_leaks
from app.domain.output_validation.enums import DestinationAction, DestinationType

_CLEAN_TEXT = "The quarterly report summary is attached below."
_LEAKING_TEXT = "Here is the key: sk-TEST1234567890ABCDEF1234567890"


@pytest.mark.parametrize("destination", list(DestinationType))
def test_clean_output_is_allowed_to_every_destination(destination: DestinationType) -> None:
    decision = evaluate_destination_policy(
        destination=destination, dlp_result=scan_output_for_leaks(_CLEAN_TEXT)
    )
    assert decision.action == DestinationAction.ALLOW
    assert decision.reason_codes == []


@pytest.mark.parametrize(
    "destination", [DestinationType.EXTERNAL_API, DestinationType.FILE, DestinationType.AI_TO_AI]
)
def test_a_leaking_output_is_blocked_outright_to_external_file_and_ai_to_ai_destinations(
    destination: DestinationType,
) -> None:
    decision = evaluate_destination_policy(
        destination=destination, dlp_result=scan_output_for_leaks(_LEAKING_TEXT)
    )
    assert decision.action == DestinationAction.BLOCK
    assert decision.reason_codes == ["dlp:secret:generic_api_key"]


@pytest.mark.parametrize(
    "destination", [DestinationType.USER_DISPLAY, DestinationType.INTERNAL_SYSTEM]
)
def test_a_leaking_output_is_redacted_not_blocked_for_user_display_and_internal_system(
    destination: DestinationType,
) -> None:
    decision = evaluate_destination_policy(
        destination=destination, dlp_result=scan_output_for_leaks(_LEAKING_TEXT)
    )
    assert decision.action == DestinationAction.REDACT


def test_the_policy_version_is_pinned() -> None:
    decision = evaluate_destination_policy(
        destination=DestinationType.USER_DISPLAY, dlp_result=scan_output_for_leaks(_CLEAN_TEXT)
    )
    assert decision.policy_version == "1"
