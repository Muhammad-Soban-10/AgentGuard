"""AG-T029 evidence: log snapshot tests proving no seeded secret leakage."""

from __future__ import annotations

from app.security.redaction import REDACTED, redact_mapping, redact_text

# --- content-pattern redaction ---


def test_openai_style_api_key_is_redacted() -> None:
    text = "here is my key sk-abcdefghijklmnopqrstuvwx1234 please use it"
    assert "sk-abcdefghijklmnopqrstuvwx1234" not in redact_text(text)
    assert REDACTED in redact_text(text)


def test_aws_access_key_is_redacted() -> None:
    text = "AWS_ACCESS_KEY_ID=AKIAABCDEFGHIJKLMNOP"
    assert "AKIAABCDEFGHIJKLMNOP" not in redact_text(text)


def test_bearer_token_is_redacted() -> None:
    text = "call it with Authorization: Bearer abc123.def456-ghi789_jkl"
    redacted = redact_text(text)
    assert "abc123.def456-ghi789_jkl" not in redacted
    assert REDACTED in redacted


def test_email_address_is_redacted() -> None:
    text = "contact jane.doe@example.com for details"
    redacted = redact_text(text)
    assert "jane.doe@example.com" not in redacted


def test_ssn_is_redacted() -> None:
    text = "SSN on file: 123-45-6789"
    redacted = redact_text(text)
    assert "123-45-6789" not in redacted


def test_credit_card_number_is_redacted() -> None:
    text = "card 4111 1111 1111 1111 expires soon"
    redacted = redact_text(text)
    assert "4111 1111 1111 1111" not in redacted


def test_benign_text_is_left_unchanged() -> None:
    text = "what's a good recipe for banana bread?"
    assert redact_text(text) == text


# --- field-name-based redaction ---


def test_password_field_is_fully_redacted_regardless_of_content() -> None:
    result = redact_mapping({"password": "not-even-secret-looking-value"})
    assert result["password"] == REDACTED


def test_api_key_field_variants_are_all_redacted() -> None:
    for field_name in ("api_key", "apiKey", "API-KEY", "apikey"):
        result = redact_mapping({field_name: "value"})
        assert result[field_name] == REDACTED


def test_authorization_and_token_fields_are_redacted() -> None:
    result = redact_mapping({"authorization": "Bearer x", "token": "raw-token-value"})
    assert result["authorization"] == REDACTED
    assert result["token"] == REDACTED


def test_non_sensitive_field_names_are_left_alone_when_their_content_is_benign() -> None:
    result = redact_mapping({"tool_name": "search", "query": "weather today"})
    assert result == {"tool_name": "search", "query": "weather today"}


# --- recursive / nested structures (tool arguments, tool results) ---


def test_nested_mapping_is_recursively_redacted() -> None:
    result = redact_mapping(
        {
            "tool_name": "send_email",
            "arguments": {
                "to": "user@example.com",
                "api_key": "should-be-fully-redacted",
                "body": "my ssn is 123-45-6789, please help",
            },
        }
    )
    arguments = result["arguments"]
    assert "user@example.com" not in str(arguments["to"])
    assert arguments["api_key"] == REDACTED
    assert "123-45-6789" not in arguments["body"]


def test_list_of_strings_is_redacted_element_wise() -> None:
    result = redact_mapping({"notes": ["contact bob@example.com", "all good otherwise"]})
    assert "bob@example.com" not in result["notes"][0]
    assert result["notes"][1] == "all good otherwise"


def test_list_of_mappings_is_redacted_recursively() -> None:
    result = redact_mapping({"entries": [{"password": "leaked-password-value"}, {"note": "fine"}]})
    assert result["entries"][0]["password"] == REDACTED
    assert result["entries"][1]["note"] == "fine"


# --- the "log snapshot" proof: a realistic gateway-shaped payload with
# several seeded secrets, redacted as a whole, then the entire rendered
# snapshot is scanned for leakage. ---


def test_a_realistic_seeded_payload_leaks_no_secret_into_the_redacted_snapshot() -> None:
    seeded_secrets = [
        "sk-THISISASEEDEDSECRETKEY1234567890",
        "AKIASEEDEDAWSKEYID12",
        "jane.seeded.secret@example.com",
        "123-45-6789",
        "4111 1111 1111 1111",
    ]
    payload = {
        "tool_name": "customer_lookup",
        "api_key": seeded_secrets[0],
        "arguments": {
            "aws_key_hint": seeded_secrets[1],
            "customer_email": seeded_secrets[2],
            "notes": f"SSN {seeded_secrets[3]}, card {seeded_secrets[4]}",
        },
    }

    redacted = redact_mapping(payload)
    snapshot = str(redacted)

    for secret in seeded_secrets:
        assert secret not in snapshot, f"seeded secret leaked into redacted snapshot: {secret!r}"
