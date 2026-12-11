"""Size- and depth-limited decoding into JSON data types."""

from __future__ import annotations

import json
import math
from typing import Any

try:
  import yaml
except ImportError:
  yaml = None

from ..errors import ContractError, ErrorCode, pointer

MAX_DOCUMENT_BYTES = 1024 * 1024
MAX_DOCUMENT_DEPTH = 64


def document_text(content: str | bytes, max_bytes: int, path: str) -> str:
  if len(content) > max_bytes:
    raise ContractError(path, "Document exceeds the byte limit.", ErrorCode.RESOURCE_LIMIT)
  try:
    if isinstance(content, bytes):
      return content.decode("utf-8")
    size = len(content.encode("utf-8"))
  except UnicodeError as exc:
    raise ContractError(path, "Document must be valid UTF-8.") from exc
  if size > max_bytes:
    raise ContractError(path, "Document exceeds the byte limit.", ErrorCode.RESOURCE_LIMIT)
  return content


def _check_depth(depth: int, path: str) -> None:
  if depth > MAX_DOCUMENT_DEPTH:
    raise ContractError(path, "Document nesting exceeds the limit.", ErrorCode.RESOURCE_LIMIT)


def _check_scalar(value: Any, path: str) -> None:
  if type(value) is float and not math.isfinite(value):
    raise ContractError(path, "Non-finite numbers are not allowed.")
  if type(value) is str:
    try:
      value.encode("utf-8")
    except UnicodeError as exc:
      raise ContractError(path, "String must be valid Unicode.") from exc
  elif type(value) not in (type(None), bool, int, float):
    raise ContractError(path, "Expected a JSON scalar.")


def _check_key(key: object, path: str) -> None:
  if not isinstance(key, str):
    raise ContractError(path, "Object keys must be strings.")
  _check_scalar(key, path)


class _ObjectPairs(list):
  """Distinguish JSON objects from arrays until duplicates are checked."""


def _json_tree(value: Any, path: str, depth: int = 0) -> Any:
  _check_depth(depth, path)
  if isinstance(value, _ObjectPairs):
    pairs = value
  elif type(value) is dict:
    pairs = value.items()
  elif type(value) is list:
    return [_json_tree(item, pointer(path, i), depth + 1) for i, item in enumerate(value)]
  else:
    _check_scalar(value, path)
    return value

  result = {}
  for key, item in pairs:
    _check_key(key, path)
    position = pointer(path, key)
    if key in result:
      raise ContractError(position, "Duplicate object key.")
    result[key] = _json_tree(item, position, depth + 1)
  return result


def check_json_value(value: Any, path: str) -> None:
  """Validate a Python value as an acyclic, depth-limited JSON value."""
  _json_tree(value, path)


if yaml is not None:
  class _BoundedLoader(yaml.SafeLoader):
    def __init__(self, text: str, path: str):
      super().__init__(text)
      self.path = path
      self.depth = 0

    def compose_node(self, parent, index):
      if self.check_event(yaml.AliasEvent):
        raise ContractError(self.path, "YAML aliases are not allowed.")
      _check_depth(self.depth, self.path)
      self.depth += 1
      try:
        return super().compose_node(parent, index)
      finally:
        self.depth -= 1


_TAG_PREFIX = "tag:yaml.org,2002:"
_SCALAR_TAGS = {_TAG_PREFIX + tag for tag in ("null", "bool", "int", "float", "str")}


def _yaml_tree(loader, node, path: str) -> Any:
  if node.tag == _TAG_PREFIX + "seq" and isinstance(node, yaml.SequenceNode):
    return [_yaml_tree(loader, item, pointer(path, i)) for i, item in enumerate(node.value)]
  if node.tag == _TAG_PREFIX + "map" and isinstance(node, yaml.MappingNode):
    result = {}
    for key_node, value_node in node.value:
      if key_node.tag != _TAG_PREFIX + "str" or not isinstance(key_node, yaml.ScalarNode):
        raise ContractError(path, "YAML mapping keys must be strings. Merge keys are disallowed.")
      key = key_node.value
      _check_key(key, path)
      position = pointer(path, key)
      if key in result:
        raise ContractError(position, "Duplicate object key.")
      result[key] = _yaml_tree(loader, value_node, position)
    return result
  if node.tag in _SCALAR_TAGS and isinstance(node, yaml.ScalarNode):
    try:
      value = loader.construct_object(node)
    except (ValueError, OverflowError, KeyError) as exc:
      raise ContractError(path, "Invalid YAML scalar.") from exc
    _check_scalar(value, path)
    return value
  raise ContractError(path, "YAML tag or value type is outside the JSON data model.")


def parse_document(
    content: str | bytes,
    fmt: str,
    *,
    path: str = "",
    max_bytes: int = MAX_DOCUMENT_BYTES,
) -> Any:
  """Read a strict JSON or safe YAML document without resolving references."""
  text = document_text(content, max_bytes, path)
  if fmt == "json":
    try:
      value = json.loads(text, object_pairs_hook=_ObjectPairs, parse_constant=float)
    except RecursionError as exc:
      raise ContractError(path, "Document nesting exceeds the limit.", ErrorCode.RESOURCE_LIMIT) from exc
    except (ValueError, OverflowError) as exc:
      raise ContractError(path, "Malformed JSON document.") from exc
    return _json_tree(value, path)
  if fmt not in ("yaml", "yml"):
    raise ContractError(path, "Expected JSON or YAML document format.")
  if yaml is None:
    raise ContractError(path, "PyYAML is required to parse extension YAML.")
  loader = None
  try:
    loader = _BoundedLoader(text, path)
    node = loader.get_single_node()
    return None if node is None else _yaml_tree(loader, node, path)
  except yaml.YAMLError as exc:
    mark = getattr(exc, "problem_mark", None)
    position = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
    raise ContractError(path, f"Malformed YAML document{position}.") from exc
  finally:
    if loader is not None:
      loader.dispose()
