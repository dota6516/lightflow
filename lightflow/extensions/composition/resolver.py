"""Resolve exact static references and verify frozen definition closures."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Callable, Mapping

from lightflow import Lightflow

from ..contracts import DefinitionHandle, Manifest, WorkflowReference
from ..contracts.definition import exact_version, logical_id
from ..errors import ContractError, ErrorCode, pointer
from ..manifest import parse_manifest
from ..schemas import MAX_DOCUMENT_BYTES
from ..storage.definition_store import (
    DefinitionSnapshot, DefinitionStore, FreezeContext, static_references,
)
from ..storage.local_files import read_local_file

MAX_STATIC_DEPTH = 8
MAX_STATIC_INSTANCES = 128
_FORMATS = {
    ".json": "json", ".yml": "yaml", ".yaml": "yaml",
    ".textproto": "textproto", ".txtpb": "textproto", ".pbtxt": "textproto",
}


def _check_reference(reference: WorkflowReference) -> None:
  logical_id(reference.id, "/workflow/id")
  exact_version(reference.version, "/workflow/version")


class StaticCatalog:
  """Trusted ID/version to local file mapping. Locators never come from a DAG."""

  def __init__(
      self,
      source_root: str | os.PathLike[str],
      entries: Mapping[WorkflowReference, str | os.PathLike[str]],
  ):
    self._root = Path(source_root).absolute()
    self._entries = {}
    for reference, path in entries.items():
      _check_reference(reference)
      locator = os.fspath(path)
      path_components = locator.split("/")
      if (
          any(part in ("", ".", "..") for part in path_components)
          or any(char in locator for char in "\\:\x00")
      ):
        raise ContractError("/catalog", "Catalog entries must be contained relative file paths.")
      fmt = _FORMATS.get(Path(locator).suffix.lower())
      if fmt is None:
        raise ContractError("/catalog", "Catalog entries require a known manifest extension.")
      self._entries[reference] = (tuple(path_components), fmt)

  def read(self, reference: WorkflowReference) -> Manifest | Lightflow:
    _check_reference(reference)
    # There is no fallback to another version or direct filesystem location.
    if reference not in self._entries:
      raise ContractError("/workflow/version", "Exact workflow catalog entry is unavailable.",
                          ErrorCode.DIGEST_MISMATCH)
    parts, fmt = self._entries[reference]
    return parse_manifest(read_local_file(self._root, parts, MAX_DOCUMENT_BYTES), fmt)


@dataclass
class _ClosureBudget:
  instances: int = 0

  def visit(self, definition_id: str, ancestors: tuple[str, ...]) -> tuple[str, ...]:
    if definition_id in ancestors:
      raise ContractError("/workflow", "Logical workflow ID repeats on the active branch.",
                          ErrorCode.GRAPH_CYCLE)
    self.instances += 1
    if len(ancestors) > MAX_STATIC_DEPTH or self.instances > MAX_STATIC_INSTANCES:
      raise ContractError("/workflow", "Static workflow closure exceeds its depth or instance budget.",
                          ErrorCode.RESOURCE_LIMIT)
    return (*ancestors, definition_id)


class StaticResolver:
  """Freeze from trusted catalog input and restore only from a verified handle."""

  def __init__(
      self,
      catalog: StaticCatalog,
      store: DefinitionStore,
      current_context: Callable[[], FreezeContext],
  ):
    self.catalog = catalog
    self.store = store
    self._current_context = current_context

  def freeze(self, reference: WorkflowReference) -> DefinitionSnapshot:
    _check_reference(reference)
    return self._freeze(reference, None, None)

  def freeze_manifest(
      self,
      definition_id: str,
      definition: Manifest | Lightflow,
      *,
      source_plan_digest: str | None = None,
  ) -> DefinitionSnapshot:
    """Freeze an explicitly supplied root and all its catalog dependencies."""
    logical_id(definition_id, "/definition_id")
    return self._freeze(WorkflowReference(definition_id, ""), definition, source_plan_digest)

  def _freeze(
      self,
      root: WorkflowReference,
      supplied: Manifest | Lightflow | None,
      source_plan_digest: str | None,
  ) -> DefinitionSnapshot:
    context = self._current_context()
    budget = _ClosureBudget()
    definitions = {}
    snapshots = {}

    def visit(reference: WorkflowReference, ancestors: tuple[str, ...]) -> DefinitionSnapshot:
      branch = budget.visit(reference.id, ancestors)
      if reference not in definitions:
        definitions[reference] = self.catalog.read(reference)
      definition = definitions[reference]
      # Traverse each occurrence, even when its bytes have already been frozen.
      # Ancestors, depth and instance counts are properties of a call path.
      children = {
          stage: visit(child, branch).handle
          for stage, child in static_references(definition).items()
      }
      if reference not in snapshots:
        snapshots[reference] = self.store.put(
            reference.id, definition, context, children,
            definition_version=reference.version or None,
            source_plan_digest=source_plan_digest if not ancestors else None,
        )
      return snapshots[reference]

    if supplied is not None:
      definitions[root] = supplied
    return visit(root, ())

  def restore(self, handle: DefinitionHandle) -> DefinitionSnapshot:
    """Verify the original static closure recursively, without reading the catalog."""
    context = self._current_context()
    budget = _ClosureBudget()
    snapshots = {}

    def visit(
        current: DefinitionHandle, ancestors: tuple[str, ...], expected_version: str | None = None
    ) -> DefinitionSnapshot:
      branch = budget.visit(current.definition_id, ancestors)
      if current.definition_digest not in snapshots:
        snapshot = self.store.load(current, context)
        snapshots[current.definition_digest] = (snapshot, static_references(snapshot.definition()))
      snapshot, children = snapshots[current.definition_digest]
      if snapshot.handle != current:
        raise ContractError("", "A repeated handle differs from previously verified content.",
                            ErrorCode.DIGEST_MISMATCH)
      if expected_version is not None and snapshot.metadata_dict()["definition_version"] != expected_version:
        raise ContractError("/definition_version", "Frozen child version differs.", ErrorCode.DIGEST_MISMATCH)
      for stage, reference in children.items():
        child = snapshot.child_handle(stage)
        if child.definition_id != reference.id:
          raise ContractError(pointer("/static_children", stage), "Frozen child identity differs.",
                              ErrorCode.DIGEST_MISMATCH)
        visit(child, branch, reference.version)
      return snapshot

    return visit(handle, ())
