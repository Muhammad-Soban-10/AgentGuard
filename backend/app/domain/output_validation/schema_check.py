"""Output schema validation (AG-T066).

A small, self-contained structural validator over a JSON-Schema-shaped
subset (`type`, `properties`, `required`, `items`, `enum`) rather than a
new third-party dependency - the same "hand-roll a small, pure, versioned
checker" judgment call `app.domain.tool_authorization.classification`
already made for its own fixed rule set. It covers exactly what a
structured-output gate needs: is this JSON shaped the way the caller
declared it would be, before it is released or handed to a downstream
action - not general-purpose JSON Schema (no `$ref`, `oneOf`, format
validators, etc.)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

OUTPUT_SCHEMA_VALIDATOR_VERSION = "1"

_TYPE_CHECKS: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "number": (int, float),
    "integer": (int,),
    "boolean": (bool,),
    "null": (type(None),),
}


class OutputSchemaValidationResult(BaseModel):
    """The result of validating one output value against one declared
    schema (AG-T066)."""

    model_config = ConfigDict(extra="forbid")

    validator_version: str
    valid: bool
    errors: list[str] = Field(default_factory=list, max_length=50)


def _validate_node(value: Any, schema: dict[str, object], path: str) -> list[str]:
    errors: list[str] = []
    expected_type = schema.get("type")
    if isinstance(expected_type, str):
        allowed_types = _TYPE_CHECKS.get(expected_type)
        # JSON Schema treats booleans and integers/numbers as distinct types
        # even though Python's `bool` is a subclass of `int` - a bare `True`
        # must never satisfy an "integer"/"number" schema, and vice versa.
        is_bool_mismatch = isinstance(value, bool) and expected_type in ("integer", "number")
        if allowed_types is not None and (is_bool_mismatch or not isinstance(value, allowed_types)):
            errors.append(f"{path}: expected type {expected_type!r}, got {type(value).__name__!r}")
            return errors  # a type mismatch makes descending further meaningless
    allowed_values = schema.get("enum")
    if isinstance(allowed_values, list) and value not in allowed_values:
        errors.append(f"{path}: value {value!r} is not one of the allowed enum values")
    if expected_type == "object" and isinstance(value, dict):
        properties = schema.get("properties")
        properties = properties if isinstance(properties, dict) else {}
        required = schema.get("required")
        for key in required if isinstance(required, list) else []:
            if key not in value:
                errors.append(f"{path}.{key}: required field is missing")
        for key, subschema in properties.items():
            if key in value and isinstance(subschema, dict):
                errors.extend(_validate_node(value[key], subschema, f"{path}.{key}"))
    if expected_type == "array" and isinstance(value, list):
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                errors.extend(_validate_node(item, item_schema, f"{path}[{index}]"))
    return errors


def validate_output_schema(
    output: object, expected_schema: dict[str, object]
) -> OutputSchemaValidationResult:
    """Validate `output` against `expected_schema`. `output` is typed
    `object` (not `dict[str, object]`) because a schema's top-level `type`
    need not be `object` - a tool may legitimately be declared to return a
    bare string, a list, or a number."""
    errors = _validate_node(output, expected_schema, "$")
    return OutputSchemaValidationResult(
        validator_version=OUTPUT_SCHEMA_VALIDATOR_VERSION, valid=not errors, errors=errors
    )


__all__ = [
    "OUTPUT_SCHEMA_VALIDATOR_VERSION",
    "OutputSchemaValidationResult",
    "validate_output_schema",
]
