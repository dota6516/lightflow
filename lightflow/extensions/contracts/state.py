"""Shared runtime, persistence and diagnostic records."""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal, Mapping

from ..errors import Diagnostic


class RunState(str, Enum):
  PREPARED = "PREPARED"
  RUNNING = "RUNNING"
  WAITING_GATE = "WAITING_GATE"
  WAITING_CHILD = "WAITING_CHILD"
  COMPLETED = "COMPLETED"
  FAILED = "FAILED"
  ABORTED = "ABORTED"
  NEEDS_RECONCILIATION = "NEEDS_RECONCILIATION"


class InvocationPhase(str, Enum):
  PREPARED = "PREPARED"
  WAITING = "WAITING"
  RESULT_READY = "RESULT_READY"
  PARENT_COMMITTED = "PARENT_COMMITTED"


class OutcomeKind(str, Enum):
  COMPLETED = "COMPLETED"
  WAITING = "WAITING"
  FAILED = "FAILED"
  ABORTED = "ABORTED"
  NEEDS_RECONCILIATION = "NEEDS_RECONCILIATION"


@dataclass(frozen=True)
class ExecutionContext:
  """Control-plane context for a request. An empty scope grants no permission."""

  actor: str | None = None
  permissions: frozenset[str] = frozenset()
  root_id: str | None = None
  instance_id: str | None = None
  stage_id: str | None = None
  protected: bool = True


@dataclass(frozen=True)
class Checkpoint:
  checkpoint_id: str
  root_instance_id: str
  instance_id: str
  stage_id: str
  path: tuple[str, ...]
  revision: int
  kind: Literal["agent", "human", "poll"]
  definition_digest: str
  instructions: str
  payload_schema: Mapping[str, Any]
  required_scope: str | None
  allowed_resolutions: tuple[str, ...]


@dataclass(frozen=True)
class CheckpointResponse:
  root_id: str
  checkpoint_id: str
  expected_revision: int
  resolution: str
  payload: Mapping[str, Any]
  response_id: str
  approval_ref: str | None = None


@dataclass(frozen=True)
class InvocationKey:
  parent_id: str
  stage_id: str
  generation: int


@dataclass(frozen=True)
class WorkflowInstance:
  instance_id: str
  root_id: str
  definition_digest: str
  input_digest: str
  passport_locator: str
  state: RunState
  state_revision: int
  created_at: str
  parent_invocation: InvocationKey | None = None


@dataclass(frozen=True)
class InvocationRecord:
  key: InvocationKey
  child_id: str
  definition_digest: str
  input_digest: str
  permissions: frozenset[str]
  phase: InvocationPhase
  result_digest: str | None = None
  error_ref: str | None = None


@dataclass(frozen=True)
class CheckpointRecord:
  checkpoint: Checkpoint
  status: Literal["OPEN", "CONSUMED", "CANCELLED"]
  consumed_response_id: str | None = None


@dataclass(frozen=True)
class RunOutcome:
  kind: OutcomeKind
  instance_id: str
  state_revision: int
  native_state_ref: str | None = None
  diagnostics: tuple[Diagnostic, ...] = ()
  outputs: Mapping[str, Any] | None = None
  checkpoint: Checkpoint | None = None
  error: Diagnostic | None = None
  reason: str | None = None

  def __post_init__(self):
    if not isinstance(self.kind, OutcomeKind):
      raise ValueError("Expected a RunOutcome kind.")
    fields_for_kind = {
        OutcomeKind.COMPLETED: "outputs",
        OutcomeKind.WAITING: "checkpoint",
        OutcomeKind.FAILED: "error",
        OutcomeKind.ABORTED: "reason",
        OutcomeKind.NEEDS_RECONCILIATION: "error",
    }
    present = {
        name for name in ("outputs", "checkpoint", "error", "reason")
        if getattr(self, name) is not None
    }
    expected = fields_for_kind[self.kind]
    if present != {expected}:
      raise ValueError(f"{self.kind.value} requires exactly {expected}.")


@dataclass(frozen=True)
class DiagnosticEnvelope:
  operation: str
  status: str
  root_id: str | None = None
  active_path: tuple[str, ...] = ()
  revision: int | None = None
  checkpoint: Checkpoint | None = None
  next_operation: str | None = None
  diagnostics: tuple[Diagnostic, ...] = ()

  def to_dict(self) -> dict:
    result = {
        "schema_version": 1,
        "operation": self.operation,
        "status": self.status,
        "active_path": list(self.active_path),
        "diagnostics": [item.to_dict() for item in self.diagnostics],
    }
    for name in ("root_id", "revision", "next_operation"):
      value = getattr(self, name)
      if value is not None:
        result[name] = value
    if self.checkpoint is not None:
      result["checkpoint"] = {
          "id": self.checkpoint.checkpoint_id,
          "kind": self.checkpoint.kind,
          "instance_id": self.checkpoint.instance_id,
          "stage_id": self.checkpoint.stage_id,
      }
    return result
