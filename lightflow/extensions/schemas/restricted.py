"""The G0-approved bounded subset of JSON Schema Draft 2020-12."""

from __future__ import annotations

import json
from typing import Any

from ..errors import ContractError, ErrorCode, pointer
from .document import check_json_value

MAX_SCHEMA_BYTES = 64 * 1024
MAX_SCHEMA_DEPTH = 16
MAX_ENUM_ITEMS = 128

_TYPE_KEYWORDS = {
    "object": {"properties", "required", "additionalProperties"},
    "array": {"items", "minItems", "maxItems"},
    "string": {"minLength", "maxLength"},
    "boolean": set(),
    "integer": {"minimum", "maximum"},
    "number": {"minimum", "maximum"},
    "null": set(),
}


def _schema_node(node: Any, path: str, depth: int) -> None:
  if depth > MAX_SCHEMA_DEPTH:
    raise ContractError(path, "Schema nesting exceeds the limit.", ErrorCode.RESOURCE_LIMIT)
  if type(node) is not dict:
    raise ContractError(path, "Expected a schema object.")
  kind = node.get("type")
  if not isinstance(kind, str) or kind not in _TYPE_KEYWORDS:
    raise ContractError(pointer(path, "type"), "Expected one supported JSON type.")
  if depth == 1 and kind != "object":
    raise ContractError(pointer(path, "type"), "The contract root must be an object.")

  allowed = {"type", "enum"} | _TYPE_KEYWORDS[kind]
  for key in node:
    if key not in allowed:
      raise ContractError(pointer(path, key), "Unsupported schema keyword for this type.")

  if "enum" in node:
    values = node["enum"]
    if not isinstance(values, list) or not values:
      raise ContractError(pointer(path, "enum"), "Expected a non-empty array.")
    if len(values) > MAX_ENUM_ITEMS:
      raise ContractError(pointer(path, "enum"), "Enum exceeds the item limit.", ErrorCode.RESOURCE_LIMIT)
  if "properties" in node:
    properties = node["properties"]
    if not isinstance(properties, dict):
      raise ContractError(pointer(path, "properties"), "Expected an object of property schemas.")
    for key, child in properties.items():
      _schema_node(child, pointer(path, "properties", key), depth + 1)
  if "items" in node:
    _schema_node(node["items"], pointer(path, "items"), depth + 1)
  if "additionalProperties" in node and type(node["additionalProperties"]) is not bool:
    raise ContractError(pointer(path, "additionalProperties"), "Expected a boolean.")


def _validator(path: str = ""):
  try:
    from jsonschema import Draft202012Validator
  except ImportError as exc:
    raise ContractError(path, "jsonschema is required for extension schemas.") from exc
  return Draft202012Validator


def validate_schema(schema: Any, *, path: str = "") -> None:
  """Check dialect, limits and schema shape before processing any values."""
  check_json_value(schema, path)
  try:
    contents = json.dumps(schema, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
  except ValueError as exc:
    raise ContractError(path, "Schema cannot be represented as bounded JSON.") from exc
  if len(contents.encode("utf-8")) > MAX_SCHEMA_BYTES:
    raise ContractError(path, "Schema exceeds the byte limit.", ErrorCode.RESOURCE_LIMIT)
  _schema_node(schema, path, 1)
  # Meta-schema resources are built into jsonschema. The allowlist above
  # excludes references, identifiers and dialect overrides in user input.
  validator = _validator(path)
  from jsonschema.exceptions import SchemaError
  try:
    validator.check_schema(schema)
  except SchemaError as exc:
    raise ContractError(
        pointer(path, *exc.path), "Invalid value for schema keyword."
    ) from exc


def validate_value(
    value: Any,
    schema: dict,
    *,
    path: str = "",
    code: ErrorCode = ErrorCode.SCHEMA_INVALID,
) -> None:
  """Validate input/output data with no coercion and no value in diagnostics."""
  validate_schema(schema)
  check_json_value(value, path)
  error = next(_validator()(schema).iter_errors(value), None)
  if error is None:
    return
  location = pointer(path, *error.absolute_path)
  if error.validator == "required":
    key = next(key for key in error.validator_value if key not in error.instance)
    location = pointer(location, key)
  elif error.validator == "additionalProperties":
    key = next(key for key in error.instance if key not in error.schema.get("properties", {}))
    location = pointer(location, key)
  raise ContractError(location, f"Value violates the {error.validator} constraint.", code)
