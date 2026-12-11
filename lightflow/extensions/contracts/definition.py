"""Definitions and references carried between extension components."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any, Literal, Mapping

from ..errors import ContractError, pointer

_LOGICAL_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
# Permit pinned release, prerelease and build identifiers. Ranges and paths
# contain syntax outside this grammar.
_EXACT_VERSION = re.compile(
    r"[0-9]+(?:\.[0-9]+)*(?:-[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*)?"
    r"(?:\+[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*)?"
)


def exact_version(value: object, path: str) -> str:
  if not isinstance(value, str) or len(value) > 128 or not _EXACT_VERSION.fullmatch(value):
    raise ContractError(path, "Expected an exact version.")
  return value


def logical_id(value: object, path: str) -> str:
  if not isinstance(value, str) or not _LOGICAL_ID.fullmatch(value):
    raise ContractError(path, "Expected a logical identifier of at most 64 ASCII characters.")
  return value


@dataclass(frozen=True)
class WorkflowReference:
  id: str
  version: str


BindingSource = Literal["literal", "input", "stage_output", "child_output"]


@dataclass(frozen=True)
class Binding:
  source: BindingSource
  key: str | None = None
  stage: str | None = None
  value: Any = None


@dataclass(frozen=True)
class WorkflowAction:
  workflow: WorkflowReference | None
  workflow_ref: Binding | None
  input_mapping: Mapping[str, Binding]
  output_mapping: Mapping[str, Binding]


@dataclass(frozen=True)
class Review:
  role: Literal["human", "agent"]
  scope: str | None = None


@dataclass(frozen=True)
class ManifestStage:
  name: str
  run_after: tuple[str, ...]
  workflow_action: WorkflowAction | None = None
  review: Review | None = None


@dataclass(frozen=True)
class Manifest:
  """A validated extension definition with the original data and DAG order."""

  name: str
  stages: tuple[ManifestStage, ...]
  execution_order: tuple[str, ...]
  output_mapping: Mapping[str, Binding]
  _document: str = field(repr=False)
  extension_version: Literal[1] = field(default=1, init=False)

  def to_dict(self) -> dict:
    """Return an independent copy for freezing or upstream adaptation."""
    return json.loads(self._document)

  @property
  def input_schema(self) -> dict | None:
    return self.to_dict().get("input_schema")

  @property
  def output_schema(self) -> dict | None:
    return self.to_dict().get("output_schema")


@dataclass(frozen=True)
class DefinitionHandle:
  """Content identity. Approval and trusted storage lookup are separate."""

  definition_id: str
  definition_digest: str
  manifest_digest: str
  registry_digest: str
  policy_digest: str
  compiler_version: str
  source_plan_digest: str | None = None
  handle_version: Literal[1] = field(default=1, init=False)

  @classmethod
  def from_dict(cls, data: object, *, path: str = "") -> DefinitionHandle:
    required = (
        "handle_version", "definition_id", "definition_digest", "manifest_digest",
        "registry_digest", "policy_digest", "compiler_version",
    )
    if not isinstance(data, dict):
      raise ContractError(path, "Expected a definition handle object.")
    for key in data:
      if key not in (*required, "source_plan_digest"):
        raise ContractError(pointer(path, key), "Unknown definition handle field.")
    for key in required:
      if key not in data:
        raise ContractError(pointer(path, key), "Required field is missing.")
    if type(data["handle_version"]) is not int or data["handle_version"] != 1:
      raise ContractError(pointer(path, "handle_version"), "Expected handle version 1.")
    logical_id(data["definition_id"], pointer(path, "definition_id"))
    exact_version(data["compiler_version"], pointer(path, "compiler_version"))
    for name in (*required[2:6], "source_plan_digest"):
      if name in data:
        digest = data[name]
        if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
          raise ContractError(pointer(path, name), "Expected a sha256: content digest.")
    return cls(**{key: value for key, value in data.items() if key != "handle_version"})

  def to_dict(self) -> dict:
    result = vars(self) | {"handle_version": self.handle_version}
    return {key: value for key, value in result.items() if value is not None}
