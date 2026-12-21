"""AG-T066 evidence: valid/invalid output schema tests."""

from __future__ import annotations

from app.domain.output_validation.schema_check import (
    OUTPUT_SCHEMA_VALIDATOR_VERSION,
    validate_output_schema,
)


def test_a_matching_flat_object_is_valid() -> None:
    schema: dict[str, object] = {
        "type": "object",
        "properties": {"name": {"type": "string"}, "age": {"type": "integer"}},
        "required": ["name"],
    }
    result = validate_output_schema({"name": "Alex", "age": 30}, schema)
    assert result.valid is True
    assert result.errors == []
    assert result.validator_version == OUTPUT_SCHEMA_VALIDATOR_VERSION


def test_a_missing_required_field_is_invalid() -> None:
    schema: dict[str, object] = {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    }
    result = validate_output_schema({}, schema)
    assert result.valid is False
    assert any("required" in error for error in result.errors)


def test_a_wrong_top_level_type_is_invalid() -> None:
    schema: dict[str, object] = {"type": "object"}
    result = validate_output_schema(["not", "an", "object"], schema)
    assert result.valid is False
    assert any("expected type 'object'" in error for error in result.errors)


def test_a_boolean_never_satisfies_an_integer_schema() -> None:
    """JSON Schema treats `boolean` and `integer`/`number` as distinct
    types even though Python's `bool` is a subclass of `int` - a bare
    `True` must never pass an integer-typed field."""
    schema: dict[str, object] = {"type": "integer"}
    result = validate_output_schema(True, schema)
    assert result.valid is False


def test_a_plain_integer_satisfies_a_number_schema() -> None:
    schema: dict[str, object] = {"type": "number"}
    result = validate_output_schema(42, schema)
    assert result.valid is True


def test_nested_object_and_array_items_are_validated_recursively() -> None:
    schema: dict[str, object] = {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"id": {"type": "integer"}},
                    "required": ["id"],
                },
            }
        },
        "required": ["items"],
    }
    valid_output = {"items": [{"id": 1}, {"id": 2}]}
    invalid_output = {"items": [{"id": 1}, {"name": "missing id"}]}

    assert validate_output_schema(valid_output, schema).valid is True
    invalid_result = validate_output_schema(invalid_output, schema)
    assert invalid_result.valid is False
    assert any("items[1]" in error for error in invalid_result.errors)


def test_an_enum_violation_is_reported() -> None:
    schema: dict[str, object] = {"type": "string", "enum": ["low", "medium", "high"]}
    result = validate_output_schema("critical", schema)
    assert result.valid is False
    assert any("enum" in error for error in result.errors)


def test_a_value_matching_the_enum_is_valid() -> None:
    schema: dict[str, object] = {"type": "string", "enum": ["low", "medium", "high"]}
    result = validate_output_schema("medium", schema)
    assert result.valid is True
