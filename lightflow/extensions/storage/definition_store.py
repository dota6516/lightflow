"""Content-addressed immutable workflow definitions on a local filesystem."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
from typing import Mapping

try:
  import fcntl
except ImportError:
  fcntl = None

from lightflow import Lightflow, LightflowEngine
from lightflow.engine import EngineError

from ..contracts import DefinitionHandle, Manifest, WorkflowReference
from ..contracts.definition import exact_version, logical_id
from ..errors import ContractError, ErrorCode, pointer
from ..manifest import parse_manifest
from ..schemas import MAX_DOCUMENT_BYTES, parse_document
from .digests import bytes_digest, canonical_json, content_digest, require_digest
from .local_files import read_local_file, sync_directory

# The content digest helper is also exposed alongside the snapshot contracts.
__all__ = [
    "CapabilityBinding", "DefinitionSnapshot", "DefinitionStore", "FreezeContext", "content_digest",
]


@dataclass(frozen=True)
class CapabilityBinding:
  capability_id: str
  version: str
  entry_point: str
  build_digest: str

  def __post_init__(self):
    logical_id(self.capability_id, "/capability_id")
    exact_version(self.version, "/version")
    require_digest(self.build_digest, "/build_digest")
    if not isinstance(self.entry_point, str) or not self.entry_point.strip():
      raise ContractError("/entry_point", "Expected a capability entry point.")


@dataclass(frozen=True)
class FreezeContext:
  """Immutable identity metadata supplied by the trusted launch environment."""

  registry_digest: str
  policy_digest: str
  compiler_version: str
  environment_fingerprint: str
  capabilities: tuple[CapabilityBinding, ...] = ()

  def __post_init__(self):
    require_digest(self.registry_digest, "/registry_digest")
    require_digest(self.policy_digest, "/policy_digest")
    require_digest(self.environment_fingerprint, "/environment_fingerprint")
    exact_version(self.compiler_version, "/compiler_version")
    entries = [item.entry_point for item in self.capabilities]
    if len(set(entries)) != len(entries):
      raise ContractError("/capabilities", "Each entry point must have a single capability binding.")


@dataclass(frozen=True)
class DefinitionSnapshot:
  """Verified bytes and content identity, independent of original source files."""

  handle: DefinitionHandle
  _manifest: bytes
  _metadata: bytes

  def manifest_dict(self) -> dict:
    return json.loads(self._manifest)

  def metadata_dict(self) -> dict:
    return json.loads(self._metadata)

  def definition(self) -> Manifest | Lightflow:
    return _parse_definition(self._manifest)

  def child_handle(self, stage_id: str) -> DefinitionHandle:
    children = self.metadata_dict()["static_children"]
    if stage_id not in children:
      raise ContractError(pointer("/static_children", stage_id), "No frozen child for the stage.",
                          ErrorCode.DIGEST_MISMATCH)
    return DefinitionHandle.from_dict(children[stage_id], path=pointer("/static_children", stage_id))


def static_references(definition: Manifest | Lightflow) -> dict[str, WorkflowReference]:
  if isinstance(definition, Lightflow):
    return {}
  return {
      stage.name: stage.workflow_action.workflow
      for stage in definition.stages
      if stage.workflow_action is not None and stage.workflow_action.workflow is not None
  }


def _parse_definition(content: bytes) -> Manifest | Lightflow:
  definition = parse_manifest(content, "json")
  if isinstance(definition, Lightflow):
    try:
      LightflowEngine(definition).compile()
    except EngineError as exc:
      raise ContractError("", "Native definition failed structural validation.",
                          ErrorCode.COMPILE_FAILED) from exc
  return definition


def _action_bindings(data: dict, context: FreezeContext, code: ErrorCode) -> dict:
  definitions = data.get("actions", [])
  if isinstance(definitions, dict):
    definitions = [
        {"id": action_id, "python_import": item if isinstance(item, str) else item["python_import"]}
        for action_id, item in definitions.items()
    ]
  trusted = {binding.entry_point: binding for binding in context.capabilities}
  result = {}
  for item in definitions:
    entry_point = item["python_import"]
    if entry_point not in trusted:
      raise ContractError(pointer("/actions", item["id"]), "Trusted capability binding is unavailable.", code)
    result[item["id"]] = asdict(trusted[entry_point])
  return result


def _check_children(definition: Manifest | Lightflow, children: Mapping[str, DefinitionHandle]) -> None:
  refs = static_references(definition)
  if refs.keys() != children.keys():
    raise ContractError("/static_children", "Frozen child stages differ from the manifest.",
                        ErrorCode.DIGEST_MISMATCH)
  for stage, ref in refs.items():
    if ref.id != children[stage].definition_id:
      raise ContractError(pointer("/static_children", stage), "Frozen child identity differs.",
                          ErrorCode.DIGEST_MISMATCH)


def _make_handle(metadata: dict, digest: str) -> DefinitionHandle:
  fields = (
      "definition_id", "manifest_digest", "registry_digest", "policy_digest", "compiler_version",
  )
  data = {key: metadata.get(key) for key in fields}
  data.update(handle_version=1, definition_digest=digest)
  if metadata.get("source_plan_digest") is not None:
    data["source_plan_digest"] = metadata["source_plan_digest"]
  return DefinitionHandle.from_dict(data)


class DefinitionStore:
  """An extension-local store. Readers only see fully published directories."""

  def __init__(self, state_root: str | os.PathLike[str]):
    self.root = Path(state_root) / "extension" / "definitions"

  @contextmanager
  def _writer(self):
    if fcntl is None:
      raise ContractError("", "Definition publication requires POSIX flock.",
                          ErrorCode.STATE_CONFLICT)
    try:
      self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
      # Newly created directory ancestors must also survive a restart.
      for directory in (self.root, self.root.parent, self.root.parent.parent,
                        self.root.parent.parent.parent):
        sync_directory(directory)
      fd = os.open(self.root / ".publish.lock",
                   os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
      try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
          raise OSError("Definition lock must be a regular file.")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
      finally:
        os.close(fd)
    except OSError as exc:
      raise ContractError("", "Definition publication failed.", ErrorCode.STATE_CONFLICT) from exc

  def put(
      self,
      definition_id: str,
      definition: Manifest | Lightflow,
      context: FreezeContext,
      static_children: Mapping[str, DefinitionHandle],
      *,
      definition_version: str | None = None,
      source_plan_digest: str | None = None,
  ) -> DefinitionSnapshot:
    """Publish one snapshot after its static child snapshots exist."""
    logical_id(definition_id, "/definition_id")
    if definition_version is not None:
      exact_version(definition_version, "/definition_version")
    if source_plan_digest is not None:
      require_digest(source_plan_digest, "/source_plan_digest")
    manifest_bytes = canonical_json(definition.to_dict())
    if len(manifest_bytes) > MAX_DOCUMENT_BYTES:
      raise ContractError("/manifest", "Frozen manifest exceeds its byte limit.", ErrorCode.RESOURCE_LIMIT)
    definition = _parse_definition(manifest_bytes)
    _check_children(definition, static_children)
    for stage, reference in static_references(definition).items():
      child = self.load(static_children[stage], context)
      if child.metadata_dict()["definition_version"] != reference.version:
        raise ContractError(pointer("/static_children", stage), "Frozen child version differs.",
                            ErrorCode.DIGEST_MISMATCH)
    metadata = {
        "schema_version": 1,
        "definition_id": definition_id,
        "definition_version": definition_version,
        "manifest_digest": bytes_digest(manifest_bytes),
        "registry_digest": context.registry_digest,
        "policy_digest": context.policy_digest,
        "compiler_version": context.compiler_version,
        "environment_fingerprint": context.environment_fingerprint,
        "source_plan_digest": source_plan_digest,
        "capability_bindings": _action_bindings(definition.to_dict(), context, ErrorCode.CAPABILITY_UNKNOWN),
        "static_children": {stage: child.to_dict() for stage, child in static_children.items()},
    }
    metadata_bytes = canonical_json(metadata)
    if len(metadata_bytes) > MAX_DOCUMENT_BYTES:
      raise ContractError("/metadata", "Snapshot metadata exceeds its byte limit.", ErrorCode.RESOURCE_LIMIT)
    handle = _make_handle(metadata, bytes_digest(metadata_bytes))
    destination = self.root / handle.definition_digest
    with self._writer():
      if os.path.lexists(destination):
        return self.load(handle, context)
      candidate = Path(tempfile.mkdtemp(prefix=".pending-", dir=self.root))
      try:
        for name, data in (("manifest.json", manifest_bytes), ("metadata.json", metadata_bytes)):
          with (candidate / name).open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        sync_directory(candidate)
        os.rename(candidate, destination)
        sync_directory(self.root)
      finally:
        if candidate.exists():
          shutil.rmtree(candidate)
    return self.load(handle, context)

  def load(self, handle: DefinitionHandle, context: FreezeContext) -> DefinitionSnapshot:
    """Verify frozen bytes and current environment for a single definition."""
    handle = DefinitionHandle.from_dict(handle.to_dict())
    identifier = handle.definition_digest
    metadata_bytes = read_local_file(self.root, (identifier, "metadata.json"), MAX_DOCUMENT_BYTES)
    manifest_bytes = read_local_file(self.root, (identifier, "manifest.json"), MAX_DOCUMENT_BYTES)
    if bytes_digest(metadata_bytes) != identifier or bytes_digest(manifest_bytes) != handle.manifest_digest:
      raise ContractError("", "Frozen definition digest mismatch.", ErrorCode.DIGEST_MISMATCH)
    try:
      metadata = parse_document(metadata_bytes, "json")
      if type(metadata) is not dict or metadata.get("schema_version") != 1:
        raise ContractError("/schema_version", "Unknown definition snapshot version.")
      if canonical_json(metadata) != metadata_bytes:
        raise ContractError("/metadata", "Invalid canonical snapshot metadata.")
      if metadata.get("definition_version") is not None:
        exact_version(metadata["definition_version"], "/definition_version")
      definition = _parse_definition(manifest_bytes)
      if canonical_json(definition.to_dict()) != manifest_bytes:
        raise ContractError("/manifest", "Invalid canonical snapshot manifest.")
      stored_handle = _make_handle(metadata, identifier)
      children = {
          stage: DefinitionHandle.from_dict(data, path=pointer("/static_children", stage))
          for stage, data in metadata["static_children"].items()
      }
    except (ContractError, AttributeError, KeyError) as exc:
      raise ContractError("", "Frozen definition metadata or manifest is invalid.",
                          ErrorCode.STATE_CORRUPT) from exc
    if stored_handle != handle:
      raise ContractError("", "Handle fields do not match frozen content.", ErrorCode.DIGEST_MISMATCH)
    for field in ("registry_digest", "policy_digest", "compiler_version", "environment_fingerprint"):
      if metadata[field] != getattr(context, field):
        raise ContractError(pointer("", field), "Current environment differs from the frozen definition.",
                            ErrorCode.DIGEST_MISMATCH)
    if metadata.get("capability_bindings") != _action_bindings(
        definition.to_dict(), context, ErrorCode.DIGEST_MISMATCH
    ):
      raise ContractError("/capability_bindings", "Current capability bindings differ from frozen content.",
                          ErrorCode.DIGEST_MISMATCH)
    _check_children(definition, children)
    return DefinitionSnapshot(handle, manifest_bytes, metadata_bytes)
