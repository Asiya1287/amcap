"""JSON input and output checks for capability tool calls."""

from __future__ import annotations

import json
import math
import re
from typing import Any


class StructuredValueError(ValueError):
    """A tool argument or result is not a supported structured JSON value."""


_MAX_STRUCTURED_BYTES = 16 * 1024 * 1024


def _check_object_keys(value: Any) -> None:
    pending = [value]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if isinstance(current, dict):
            if id(current) in seen:
                continue
            seen.add(id(current))
            if any(not isinstance(key, str) for key in current):
                raise StructuredValueError("object keys must be strings")
            pending.extend(current.values())
        elif isinstance(current, list):
            if id(current) in seen:
                continue
            seen.add(id(current))
            pending.extend(current)


def _json_roundtrip(value: Any) -> Any:
    _check_object_keys(value)
    try:
        encoded = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > _MAX_STRUCTURED_BYTES:
            raise StructuredValueError("structured value exceeds 16 MiB")
        return json.loads(encoded)
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        if isinstance(exc, StructuredValueError):
            raise
        raise StructuredValueError(f"value must be finite JSON data: {exc}") from exc


def _matches_type(value: Any, schema_type: str) -> bool:
    if schema_type == "object":
        return isinstance(value, dict)
    if schema_type == "array":
        return isinstance(value, list)
    if schema_type == "string":
        return isinstance(value, str)
    if schema_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and (not isinstance(value, float) or math.isfinite(value))
    if schema_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if schema_type == "boolean":
        return isinstance(value, bool)
    if schema_type == "null":
        return value is None
    return False


def _validate(schema: Any, value: Any, path: str, errors: list[str]) -> None:
    if schema is False:
        errors.append(f"{path}: value is not allowed")
        return
    if schema is True:
        return
    if not isinstance(schema, dict):
        errors.append(f"{path}: invalid tool schema")
        return
    schema_type = schema.get("type")
    if isinstance(schema_type, str) and not _matches_type(value, schema_type):
        errors.append(f"{path}: expected {schema_type}")
        return
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: value does not match const")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value is not one of the allowed values")

    if isinstance(value, dict):
        required = schema.get("required", [])
        for name in required:
            if name not in value:
                errors.append(f"{path}.{name}: required property is missing")
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for name, child_value in value.items():
                child_schema = properties.get(name)
                if child_schema is None:
                    additional = schema.get("additionalProperties", True)
                    if additional is False:
                        errors.append(f"{path}.{name}: additional property is not allowed")
                    elif isinstance(additional, (dict, bool)):
                        _validate(additional, child_value, f"{path}.{name}", errors)
                else:
                    _validate(child_schema, child_value, f"{path}.{name}", errors)
        if len(value) < schema.get("minProperties", 0):
            errors.append(f"{path}: object has too few properties")
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            errors.append(f"{path}: object has too many properties")
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: array has too few items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: array has too many items")
        item_schema = schema.get("items")
        if item_schema is not None:
            for index, item in enumerate(value):
                _validate(item_schema, item, f"{path}[{index}]", errors)
        if schema.get("uniqueItems") and len(value) != len({json.dumps(item, sort_keys=True) for item in value}):
            errors.append(f"{path}: array items must be unique")
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: string is too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: string is too long")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            errors.append(f"{path}: string does not match the required pattern")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: number is below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: number is above maximum")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: number is not above exclusive minimum")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: number is not below exclusive maximum")


def validate_tool_input(schema: Any, value: Any) -> Any:
    """Validate an input against the package format's supported schema subset."""
    structured = _json_roundtrip(value)
    errors: list[str] = []
    try:
        _validate(schema, structured, "input", errors)
    except RecursionError as exc:
        raise StructuredValueError("input nesting is too deep") from exc
    if errors:
        raise StructuredValueError("; ".join(errors))
    return structured


def normalize_tool_output(value: Any) -> Any:
    """Require a tool result to be JSON serializable and return its JSON form."""
    return _json_roundtrip(value)
