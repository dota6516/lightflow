"""Deterministic JSON and SHA-256 identifiers used in definition snapshots."""

import hashlib
import json
import re
from typing import Any

from ..errors import ContractError
from ..schemas.document import check_json_value

_SHA256 = re.compile(r"sha256:[0-9a-f]{64}")


def require_digest(value: object, path: str) -> str:
  if not isinstance(value, str) or not _SHA256.fullmatch(value):
    raise ContractError(path, "Expected a canonical SHA-256 digest.")
  return value


def canonical_json(value: Any) -> bytes:
  """Encode JSON data with stable object key ordering and UTF-8 bytes."""
  check_json_value(value, "")
  try:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")
  except ValueError as exc:
    raise ContractError("", "Data cannot be serialized as canonical JSON.") from exc


def bytes_digest(data: bytes) -> str:
  return "sha256:" + hashlib.sha256(data).hexdigest()


def content_digest(value: Any) -> str:
  return bytes_digest(canonical_json(value))
