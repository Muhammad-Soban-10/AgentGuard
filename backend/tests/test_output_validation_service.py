"""AG-T066-T068 evidence (service layer): `validate_output`/`scan_output`/
`decide_destination` are thin re-exports of their pure domain functions
(see `output_validation_service`'s own module docstring), but were
previously exercised only indirectly through API-layer tests - this file
calls them directly so the service module's own wrapper lines are covered
(AG-T083), not just the domain functions they delegate to."""

from __future__ import annotations

from app.domain.output_validation.enums import DestinationAction, DestinationType
from app.services.output_validation_service import decide_destination, scan_output, validate_output


def test_validate_output_delegates_to_the_schema_checker_for_a_valid_value() -> None:
    result = validate_output(
        {"name": "example"},
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
    )
    assert result.valid is True
    assert result.errors == []


def test_validate_output_delegates_to_the_schema_checker_for_an_invalid_value() -> None:
    result = validate_output(
        {"name": 123},
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
    )
    assert result.valid is False
    assert result.errors != []


def test_scan_output_delegates_to_the_dlp_scanner() -> None:
    result = scan_output("contact us at test.user@example.test")
    assert len(result.findings) == 1
    assert result.findings[0].rule_id == "pii:email"


def test_scan_output_reports_no_findings_on_benign_text() -> None:
    result = scan_output("nothing sensitive here")
    assert result.findings == []


def test_decide_destination_blocks_an_external_api_destination_on_a_leak() -> None:
    decision = decide_destination(
        destination=DestinationType.EXTERNAL_API,
        text="api--TEST1234567890ABCDEF1234567890 is my key: sk-TEST1234567890ABCDEF1234567890",
    )
    assert decision.action == DestinationAction.BLOCK


def test_decide_destination_allows_a_clean_output_to_any_destination() -> None:
    decision = decide_destination(destination=DestinationType.USER_DISPLAY, text="all clear")
    assert decision.action == DestinationAction.ALLOW
