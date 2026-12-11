"""Stable, JSON-ready diagnostics for extension API boundaries."""

from dataclasses import asdict, dataclass
from enum import Enum


class ErrorCode(str, Enum):
  SCHEMA_INVALID = "LF_SCHEMA_INVALID"
  GRAPH_CYCLE = "LF_GRAPH_CYCLE"
  CAPABILITY_UNKNOWN = "LF_CAPABILITY_UNKNOWN"
  BINDING_INVALID = "LF_BINDING_INVALID"
  PERMISSION_DENIED = "LF_PERMISSION_DENIED"
  APPROVAL_REQUIRED = "LF_APPROVAL_REQUIRED"
  CHECKPOINT_STALE = "LF_CHECKPOINT_STALE"
  DIGEST_MISMATCH = "LF_DIGEST_MISMATCH"
  RESOURCE_LIMIT = "LF_RESOURCE_LIMIT"
  CHILD_FAILED = "LF_CHILD_FAILED"
  OUTPUT_INVALID = "LF_OUTPUT_INVALID"
  STATE_CONFLICT = "LF_STATE_CONFLICT"
  EFFECT_UNKNOWN = "LF_EFFECT_UNKNOWN"
  COMPILE_FAILED = "LF_COMPILE_FAILED"
  STATE_CORRUPT = "LF_STATE_CORRUPT"


def pointer(base: str, *tokens: str | int) -> str:
  """Append RFC 6901 tokens to a JSON Pointer."""
  return base + "".join(
      "/" + str(token).replace("~", "~0").replace("/", "~1")
      for token in tokens
  )


@dataclass(frozen=True)
class Diagnostic:
  code: ErrorCode
  message: str
  severity: str = "error"
  retriable: bool = False
  root_id: str | None = None
  instance_id: str | None = None
  stage_id: str | None = None
  task_id: str | None = None
  json_pointer: str | None = None
  cause_ref: str | None = None
  next_operation: str | None = None

  def to_dict(self) -> dict:
    result = {key: value for key, value in asdict(self).items() if value is not None}
    result["code"] = self.code.value
    return result


class ContractError(ValueError):
  """A structural failure with a diagnostic safe to return to the caller."""

  def __init__(
      self,
      path: str,
      message: str,
      code: ErrorCode = ErrorCode.SCHEMA_INVALID,
  ):
    self.diagnostic = Diagnostic(code, message, json_pointer=path)
    super().__init__(f"{code.value} at {path or '/'}: {message}")
