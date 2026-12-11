"""Pure Manifest parsing with an explicit version boundary."""

from __future__ import annotations

from dataclasses import fields
from graphlib import CycleError
import json
import math
import os
import re
from types import MappingProxyType
from typing import Any

from lightflow import schema as native
from lightflow.engine import EngineError, LightflowEngine

from .contracts import (
    Binding, Manifest, ManifestStage, Review, WorkflowAction, WorkflowReference,
)
from .contracts.definition import exact_version, logical_id
from .errors import ContractError, ErrorCode, pointer
from .schemas import MAX_DOCUMENT_BYTES, parse_document, validate_schema
from .schemas.document import document_text
from .schemas.restricted import MAX_SCHEMA_BYTES

MAX_STAGES = 100
MAX_DEPENDENCY_EDGES = 500
_ROOT_EXTENSIONS = {"extension_version", "input_schema", "output_schema", "output_mapping"}
_STAGE_EXTENSIONS = {"workflow_action", "x_review"}
_BINDING_FIELDS = {
    "literal": {"value"},
    "input": {"key"},
    "stage_output": {"stage", "key"},
    "child_output": {"key"},
}
_FORMATS = {
    ".json": "json", ".yaml": "yaml", ".yml": "yaml",
    ".textproto": "textproto", ".txtpb": "textproto", ".pbtxt": "textproto",
}


def _object(
    value: Any,
    path: str,
    allowed: set[str] | None = None,
    *,
    required: set[str] | None = None,
    code: ErrorCode = ErrorCode.SCHEMA_INVALID,
) -> dict:
  if not isinstance(value, dict):
    raise ContractError(path, "Expected an object.", code)
  for key in value:
    if allowed is not None and key not in allowed:
      raise ContractError(pointer(path, key), "Unknown field.", code)
  for key in sorted(required or ()):
    if key not in value:
      raise ContractError(pointer(path, key), "Required field is missing.", code)
  return value


def _native_fields(model: type) -> set[str]:
  return {field.name for field in fields(model)}


def _field_key(value: Any, path: str) -> str:
  if not isinstance(value, str) or not value.strip() or re.search(r"[.\[\]]", value):
    raise ContractError(path, "Expected one field key without traversal.", ErrorCode.BINDING_INVALID)
  return value


def _binding(raw: Any, path: str, sources: set[str]) -> Binding:
  data = _object(raw, path, code=ErrorCode.BINDING_INVALID)
  source = data.get("from")
  if not isinstance(source, str) or source not in sources:
    raise ContractError(
        pointer(path, "from"), "Binding source is unavailable in this mapping.",
        ErrorCode.BINDING_INVALID,
    )
  keys = _BINDING_FIELDS[source] | {"from"}
  _object(data, path, keys, required=keys, code=ErrorCode.BINDING_INVALID)
  if source == "literal":
    return Binding(source, value=data["value"])
  key = _field_key(data["key"], pointer(path, "key"))
  stage = data.get("stage")
  if source == "stage_output" and (not isinstance(stage, str) or not stage.isidentifier()):
    raise ContractError(pointer(path, "stage"), "Expected a stage identifier.",
                        ErrorCode.BINDING_INVALID)
  return Binding(source, key=key, stage=stage)


def _mapping(raw: Any, path: str, sources: set[str]) -> MappingProxyType:
  result = {}
  for key, value in _object(raw, path, code=ErrorCode.BINDING_INVALID).items():
    position = pointer(path, key)
    _field_key(key, position)
    result[key] = _binding(value, position, sources)
  return MappingProxyType(result)


def _workflow_action(raw: Any, path: str) -> WorkflowAction:
  data = _object(raw, path, {"workflow", "workflow_ref", "input_mapping", "output_mapping"})
  if ("workflow" in data) == ("workflow_ref" in data):
    raise ContractError(path, "Specify exactly one of workflow and workflow_ref.")
  reference = None
  dynamic = None
  if "workflow" in data:
    position = pointer(path, "workflow")
    ref = _object(data["workflow"], position, {"id", "version"}, required={"id", "version"})
    reference = WorkflowReference(
        logical_id(ref["id"], pointer(position, "id")),
        exact_version(ref["version"], pointer(position, "version")),
    )
  else:
    dynamic = _binding(data["workflow_ref"], pointer(path, "workflow_ref"), {"stage_output"})
  return WorkflowAction(
      workflow=reference,
      workflow_ref=dynamic,
      input_mapping=_mapping(data.get("input_mapping", {}), pointer(path, "input_mapping"),
                             {"literal", "input", "stage_output"}),
      output_mapping=_mapping(data.get("output_mapping", {}), pointer(path, "output_mapping"),
                              {"child_output"}),
  )


def _review(raw: Any, path: str) -> Review:
  data = _object(raw, path, {"role", "scope"}, required={"role"})
  role = data["role"]
  if role not in ("agent", "human"):
    raise ContractError(pointer(path, "role"), "Expected agent or human.")
  scope = data.get("scope")
  if "scope" in data and (not isinstance(scope, str) or not scope.strip()):
    raise ContractError(pointer(path, "scope"), "Expected a non-empty scope.")
  return Review(role, scope)


def _python_action(value: Any, path: str) -> None:
  if isinstance(value, str):
    if not value.strip():
      raise ContractError(path, "Expected a non-empty action identifier.")
    return
  action = _object(value, path, _native_fields(native.PythonAction), required={"action_id"})
  if not isinstance(action["action_id"], str) or not action["action_id"].strip():
    raise ContractError(pointer(path, "action_id"), "Expected a non-empty action identifier.")
  if "static_kwargs" in action:
    _object(action["static_kwargs"], pointer(path, "static_kwargs"))


def _gate(value: Any, path: str) -> None:
  data = _object(value, path, _native_fields(native.OperatorAction))
  if data.get("json_schema", "") == "":
    return
  position = pointer(path, "json_schema")
  contract = data["json_schema"]
  if isinstance(contract, str):
    contract = parse_document(contract, "json", path=position, max_bytes=MAX_SCHEMA_BYTES)
  validate_schema(contract, path=position)


def _dependencies(stage: dict, path: str) -> tuple[str, ...]:
  value = stage.get("run_after", [])
  if isinstance(value, str):
    return (value,)
  if not isinstance(value, list):
    raise ContractError(path, "Expected an array of stage identifiers or one identifier.")
  for index, parent in enumerate(value):
    if not isinstance(parent, str):
      raise ContractError(pointer(path, index), "Expected a stage identifier.")
  return tuple(value)


def _stage(raw: Any, path: str) -> ManifestStage:
  data = _object(raw, path, _native_fields(native.Stage) | _STAGE_EXTENSIONS, required={"name"})
  name = data["name"]
  if not isinstance(name, str) or not name:
    raise ContractError(pointer(path, "name"), "Expected a non-empty stage name.")
  action_fields = ("python_action", "operator_action", "workflow_action")
  if sum(key in data for key in action_fields) > 1:
    conflict = next(key for key in reversed(action_fields) if key in data)
    raise ContractError(pointer(path, conflict), "Stage action types are mutually exclusive.")
  if "python_action" in data:
    _python_action(data["python_action"], pointer(path, "python_action"))
  if "operator_action" in data:
    _gate(data["operator_action"], pointer(path, "operator_action"))
  if "rollback_action" in data:
    _python_action(data["rollback_action"], pointer(path, "rollback_action"))
  if "retry_policy" in data:
    position = pointer(path, "retry_policy")
    retry = _object(data["retry_policy"], position, _native_fields(native.RetryPolicy))
    multiplier = retry.get("backoff_multiplier")
    if multiplier is not None:
      try:
        finite = math.isfinite(float(multiplier))
      except (ValueError, TypeError, OverflowError):
        finite = False
      if not finite:
        raise ContractError(pointer(position, "backoff_multiplier"), "Expected a finite number.")
  if "polling_policy" in data:
    position = pointer(path, "polling_policy")
    poll = _object(data["polling_policy"], position, _native_fields(native.PollingPolicy))
    if "poll_tick_action" in poll:
      _python_action(poll["poll_tick_action"], pointer(position, "poll_tick_action"))
    if "operator_action" in data or "workflow_action" in data:
      raise ContractError(position, "Polling requires its own Python execution action.")
  if "metadata" in data:
    _object(data["metadata"], pointer(path, "metadata"))

  action = None
  review = None
  if "workflow_action" in data:
    action = _workflow_action(data["workflow_action"], pointer(path, "workflow_action"))
  if "x_review" in data:
    if "operator_action" not in data:
      raise ContractError(pointer(path, "x_review"), "Review metadata requires operator_action.")
    review = _review(data["x_review"], pointer(path, "x_review"))
  return ManifestStage(name, _dependencies(data, pointer(path, "run_after")), action, review)


def _check_actions(raw: Any) -> None:
  if isinstance(raw, dict):
    for action_id, action in raw.items():
      if not isinstance(action, str):
        path = pointer("/actions", action_id)
        _object(action, path, {"python_import"}, required={"python_import"})
        if not isinstance(action["python_import"], str):
          raise ContractError(pointer(path, "python_import"), "Expected an import string.")
    return
  if not isinstance(raw, list):
    raise ContractError("/actions", "Expected an action array or registry object.")
  for index, item in enumerate(raw):
    path = pointer("/actions", index)
    names = _native_fields(native.ActionDefinition)
    action = _object(item, path, names, required=names)
    for name in names:
      if not isinstance(action[name], str):
        raise ContractError(pointer(path, name), "Expected a string.")


class _ManifestCompiler(LightflowEngine):
  """Use the native compiler without returning an executable native projection."""

  def __init__(self, workflow: native.Lightflow, stages: tuple[ManifestStage, ...]):
    super().__init__(workflow, allowed_import_prefixes=())
    self._workflow_actions = {stage.name for stage in stages if stage.workflow_action}

  def _has_stage_action(self, stage: native.Stage) -> bool:
    return stage.name in self._workflow_actions or super()._has_stage_action(stage)


def _compile(data: dict, stages: tuple[ManifestStage, ...]) -> tuple[str, ...]:
  base = {key: item for key, item in data.items() if key not in _ROOT_EXTENSIONS}
  base["stages"] = []
  for index, stage in enumerate(data["stages"]):
    item = {key: value for key, value in stage.items() if key not in _STAGE_EXTENSIONS}
    try:
      base["stages"].append(native.Stage.from_dict(item))
    except (ValueError, TypeError, AttributeError, OverflowError) as exc:
      raise ContractError(pointer("/stages", index), "Invalid native stage fields.") from exc
  try:
    workflow = native.Lightflow.from_dict(base)
    return tuple(_ManifestCompiler(workflow, stages).compile())
  except EngineError as exc:
    if isinstance(exc.__cause__, CycleError):
      raise ContractError("/stages", "Workflow dependencies are cyclic.", ErrorCode.GRAPH_CYCLE) from exc
    message = str(exc)
    for index, stage in enumerate(stages):
      if message.startswith(f"Stage '{stage.name}'"):
        path = pointer("/stages", index)
        if "depends on non-existent" in message:
          path = pointer(path, "run_after")
        elif "(run_if)" in message or ": run_if " in message:
          path = pointer(path, "run_if")
        raise ContractError(path, "Stage failed native structural validation.",
                            ErrorCode.COMPILE_FAILED) from exc
    raise ContractError("/stages", "Workflow failed native structural validation.",
                        ErrorCode.COMPILE_FAILED) from exc
  except (ValueError, TypeError, AttributeError, OverflowError) as exc:
    raise ContractError("", "Invalid native manifest fields.") from exc


def _check_binding_stages(
    stages: tuple[ManifestStage, ...],
    order: tuple[str, ...],
    output_mapping: MappingProxyType,
) -> None:
  by_name = {stage.name: stage for stage in stages}
  ancestors = {}
  for name in order:
    parents = by_name[name].run_after
    ancestors[name] = set(parents)
    for parent in parents:
      ancestors[name].update(ancestors[parent])
  for index, stage in enumerate(stages):
    action = stage.workflow_action
    if action is None:
      continue
    base = pointer("/stages", index, "workflow_action")
    if action.workflow_ref is not None and action.workflow_ref.stage not in ancestors[stage.name]:
      raise ContractError(pointer(base, "workflow_ref", "stage"),
                          "Handle binding must reference a dependency ancestor.",
                          ErrorCode.BINDING_INVALID)
    for key, binding in action.input_mapping.items():
      if binding.source == "stage_output" and binding.stage not in ancestors[stage.name]:
        raise ContractError(pointer(base, "input_mapping", key, "stage"),
                            "Input binding must reference a dependency ancestor.",
                            ErrorCode.BINDING_INVALID)
  for key, binding in output_mapping.items():
    if binding.source == "stage_output" and binding.stage not in by_name:
      raise ContractError(pointer("/output_mapping", key, "stage"),
                          "Output binding must reference an existing stage.",
                          ErrorCode.BINDING_INVALID)


def _extension_manifest(data: dict) -> Manifest:
  if type(data["extension_version"]) is not int or data["extension_version"] != 1:
    raise ContractError("/extension_version", "Expected extension version 1.")
  _object(data, "", _native_fields(native.Lightflow) | _ROOT_EXTENSIONS, required={"name", "stages"})
  name = data["name"]
  if not isinstance(name, str) or not name.strip():
    raise ContractError("/name", "Expected a non-empty workflow name.")
  raw_stages = data["stages"]
  if not isinstance(raw_stages, list) or not raw_stages:
    raise ContractError("/stages", "Expected a non-empty array of stages.")
  if len(raw_stages) > MAX_STAGES:
    raise ContractError("/stages", "Workflow exceeds the stage limit.", ErrorCode.RESOURCE_LIMIT)
  stages = tuple(_stage(item, pointer("/stages", i)) for i, item in enumerate(raw_stages))
  if sum(len(stage.run_after) for stage in stages) > MAX_DEPENDENCY_EDGES:
    raise ContractError("/stages", "Workflow exceeds the dependency limit.", ErrorCode.RESOURCE_LIMIT)
  _check_actions(data.get("actions", []))
  for key in ("input_schema", "output_schema"):
    if key in data:
      validate_schema(data[key], path=pointer("", key))
  output = _mapping(data.get("output_mapping", {}), "/output_mapping",
                    {"literal", "input", "stage_output"})
  order = _compile(data, stages)
  _check_binding_stages(stages, order, output)
  return Manifest(name, stages, order, output, json.dumps(data, sort_keys=True, allow_nan=False))


def parse_manifest(content: str | bytes, fmt: str | None = None) -> Manifest | native.Lightflow:
  """Parse without importing actions, simulating a run, or resolving a reference."""
  text = document_text(content, MAX_DOCUMENT_BYTES, "")
  if not text.strip():
    return native.Lightflow()
  fmt = fmt.lower().lstrip(".") if fmt else None
  if fmt is None:
    if text.lstrip().startswith("{"):
      fmt = "json"
    elif re.search(r"^\s*(?:stages|actions)\s*\{", text, re.MULTILINE):
      fmt = "textproto"
    else:
      fmt = "yaml"
  if fmt in ("textproto", "txtpb", "pbtxt"):
    return native.parse_lightflow_text(text, fmt)
  data = parse_document(text, fmt)
  if data is None:
    return native.Lightflow()
  data = _object(data, "")
  if "extension_version" in data:
    return _extension_manifest(data)
  _object(data, "", _native_fields(native.Lightflow))
  return native.Lightflow.from_dict(data)


def load_manifest(path: str | os.PathLike[str]) -> Manifest | native.Lightflow:
  """Read a local file or native manifest directory with a bounded read."""
  filename = native.resolve_lightflow_path(os.fspath(path))
  fmt = _FORMATS.get(os.path.splitext(filename)[1].lower())
  with open(filename, "rb") as source:
    return parse_manifest(source.read(MAX_DOCUMENT_BYTES + 1), fmt)
