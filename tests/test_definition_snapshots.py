"""Freeze and restore loops against a real temporary local filesystem."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest import mock

from lightflow.extensions.composition.resolver import StaticCatalog, StaticResolver
from lightflow.extensions.contracts import WorkflowReference
from lightflow.extensions.errors import ContractError, ErrorCode
from lightflow.extensions.storage.definition_store import (
    CapabilityBinding, DefinitionStore, FreezeContext, content_digest,
)
from lightflow.extensions.storage.fingerprint import InstalledComponent, capture_environment

BLUE = "sha256:" + "1" * 64
GREEN = "sha256:" + "2" * 64


@unittest.skipUnless(os.name == "posix", "Snapshot tests require a local POSIX filesystem")
class DefinitionSnapshotTest(unittest.TestCase):

  def setUp(self):
    self.temp = TemporaryDirectory()
    self.addCleanup(self.temp.cleanup)
    self.root = Path(self.temp.name)
    self.source = self.root / "catalog"
    self.source.mkdir()
    self.store = DefinitionStore(self.root / "state")
    self.context = FreezeContext(BLUE, GREEN, "1.0.0", BLUE)
    self.a = WorkflowReference("A", "1.0.0")
    self.b = WorkflowReference("B", "1.0.0")
    self.c = WorkflowReference("C", "1.0.0")

  def write(self, filename, name, *children):
    file = self.source / filename
    document = {
        "extension_version": 1,
        "name": name,
        "stages": [{"name": "begin", "operator_action": {"instructions": "'fixture'"}}],
    }
    for i, child in enumerate(children):
      document["stages"].append({
          "name": f"call_{i}",
          "run_after": [document["stages"][-1]["name"]],
          "workflow_action": {"workflow": {"id": child.id, "version": child.version}},
      })
    file.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return document

  def resolver(self, catalog=None, context=None):
    if catalog is None:
      catalog = {self.a: "a.json", self.b: "b.json", self.c: "c.json"}
    return StaticResolver(
        StaticCatalog(self.source, catalog), self.store, lambda: context or self.context
    )

  def path(self, snapshot, filename):
    return self.root / "state" / "extension" / "definitions" / snapshot.handle.definition_digest / filename

  def assert_error(self, code, action):
    with self.assertRaises(ContractError) as error:
      action()
    self.assertEqual(error.exception.diagnostic.code, code)

  def test_canonical_digest_and_frozen_transitive_closure(self):
    original = self.write("a.json", "root", self.b)
    self.write("b.json", "middle", self.c)
    self.write("c.json", "leaf")
    first = self.resolver().freeze(self.a)
    self.assertEqual(first.manifest_dict(), original)
    self.assertEqual(first.child_handle("call_0").definition_id, "B")
    self.assertEqual(content_digest(original), content_digest(dict(reversed(list(original.items())))))
    original["stages"].reverse()
    self.assertNotEqual(first.handle.manifest_digest, content_digest(original))
    original["stages"].reverse()
    (self.source / "a.json").write_text(json.dumps(original, sort_keys=True))
    self.assertEqual(self.resolver().freeze(self.a).handle, first.handle)
    self.write("c.json", "different")
    changed = self.resolver().freeze(self.a)
    self.assertNotEqual(changed.handle, first.handle)
    self.assertEqual(changed.handle.manifest_digest, first.handle.manifest_digest)
    # Resume from the content store with no source files or catalog entries.
    for file in self.source.iterdir():
      file.unlink()
    restored = self.resolver({}).restore(first.handle)
    self.assertEqual(restored.manifest_dict(), original)
    middle = self.resolver({}).restore(restored.child_handle("call_0"))
    leaf = self.resolver({}).restore(middle.child_handle("call_0"))
    self.assertEqual(leaf.manifest_dict()["name"], "leaf")
    self.assertEqual(leaf.manifest_dict()["name"], self.store.load(leaf.handle, self.context).manifest_dict()["name"])

  def test_sibling_reuse_and_independent_child_snapshot(self):
    self.write("a.json", "root", self.b, self.b)
    self.write("b.json", "standalone")
    snapshot = self.resolver().freeze(self.a)
    left = snapshot.child_handle("call_0")
    self.assertEqual(left, snapshot.child_handle("call_1"))
    self.assertEqual(left, self.resolver().freeze(self.b).handle)
    self.assertEqual(left.definition_id, "B")

  def test_cycle_by_id_including_memoized_different_versions(self):
    self.write("a.json", "root", self.b)
    self.write("b.json", "middle", self.a)
    self.assert_error(ErrorCode.GRAPH_CYCLE, lambda: self.resolver().freeze(self.a))
    b2 = WorkflowReference("B", "2.0.0")
    self.write("a.json", "root", self.c, self.b)
    self.write("b.json", "Bv1", self.c)
    self.write("c.json", "middle", b2)
    self.write("b2.json", "Bv2")
    entries = {self.a: "a.json", self.b: "b.json", b2: "b2.json", self.c: "c.json"}
    self.assert_error(ErrorCode.GRAPH_CYCLE, lambda: self.resolver(entries).freeze(self.a))

  def test_resource_limits_are_checked_before_root_publish(self):
    refs = [WorkflowReference(f"D{i}", "1.0.0") for i in range(10)]
    for i, ref in enumerate(refs):
      self.write(f"{ref.id}.json", ref.id, *refs[i + 1:i + 2])
    self.assert_error(ErrorCode.RESOURCE_LIMIT, lambda: self.resolver(
        {ref: f"{ref.id}.json" for ref in refs}).freeze(refs[0]))
    self.write("a.json", "root", *[self.b] * 65)
    self.write("b.json", "middle", self.c)
    self.write("c.json", "leaf")
    self.assert_error(ErrorCode.RESOURCE_LIMIT, lambda: self.resolver().freeze(self.a))

  def test_unknown_exact_version_and_catalog_escape_rejected(self):
    self.write("b.json", "leaf")
    self.assert_error(ErrorCode.SCHEMA_INVALID, lambda: self.resolver().freeze(
        WorkflowReference("B", "latest")))
    self.assert_error(ErrorCode.DIGEST_MISMATCH, lambda: self.resolver().freeze(
        WorkflowReference("B", "2.0.0")))
    escaped = self.root / "outside.json"
    escaped.write_text((self.source / "b.json").read_text())
    for locator in ("../outside.json", str(escaped), "https://example.invalid/a.json"):
      with self.subTest(locator=locator):
        self.assert_error(ErrorCode.SCHEMA_INVALID, lambda: self.resolver({self.b: locator}))
    (self.source / "link.json").symlink_to(escaped)
    (self.source / "away").symlink_to(self.root, target_is_directory=True)
    for locator in ("link.json", "away/outside.json"):
      self.assert_error(ErrorCode.STATE_CORRUPT, lambda: self.resolver({self.b: locator}).freeze(self.b))

  def test_manifest_metadata_and_descendant_tampering_fail_closed(self):
    self.write("a.json", "root", self.b)
    self.write("b.json", "leaf")
    snapshot = self.resolver().freeze(self.a)
    child = self.resolver().restore(snapshot.child_handle("call_0"))
    for filename in ("manifest.json", "metadata.json"):
      path = self.path(snapshot, filename)
      original = path.read_bytes()
      path.write_bytes(original.replace(b'"root"', b'"changed"') if filename == "manifest.json"
                       else original.replace(b'"1.0.0"', b'"2.0.0"'))
      self.assert_error(ErrorCode.DIGEST_MISMATCH, lambda: self.resolver().restore(snapshot.handle))
      path.write_bytes(original)
    self.path(child, "manifest.json").unlink()
    self.assert_error(ErrorCode.STATE_CORRUPT, lambda: self.resolver().restore(snapshot.handle))

  def test_existing_invalid_target_is_preserved(self):
    self.write("a.json", "root")
    snapshot = self.resolver().freeze(self.a)
    metadata = self.path(snapshot, "metadata.json")
    metadata.unlink()
    self.assert_error(ErrorCode.STATE_CORRUPT, lambda: self.resolver().freeze(self.a))
    self.assertFalse(metadata.exists())

  def test_open_rejects_replaced_snapshot_file_symlink(self):
    self.write("a.json", "root")
    snapshot = self.resolver().freeze(self.a)
    manifest = self.path(snapshot, "manifest.json")
    target = self.root / "elsewhere.json"
    manifest.rename(target)
    manifest.symlink_to(target)
    self.assert_error(ErrorCode.STATE_CORRUPT, lambda: self.resolver().restore(snapshot.handle))

  def test_resume_requires_matching_environment_registry_policy_and_capability(self):
    document = self.write("a.json", "root")
    document["actions"] = {"prepare": "fixture.business.prepare"}
    (self.source / "a.json").write_text(json.dumps(document))
    binding = CapabilityBinding("prepare", "1.0.0", "fixture.business.prepare", BLUE)
    context = replace(self.context, capabilities=(binding,))
    snapshot = self.resolver(context=context).freeze(self.a)
    for changed in (
        replace(context, environment_fingerprint=GREEN),
        replace(context, registry_digest=GREEN),
        replace(context, policy_digest=BLUE),
        replace(context, compiler_version="2.0.0"),
        replace(context, capabilities=(replace(binding, version="2.0.0"),)),
        replace(context, capabilities=(replace(binding, build_digest=GREEN),)),
        self.context,
    ):
      self.assert_error(ErrorCode.DIGEST_MISMATCH,
                        lambda: self.resolver(context=changed).restore(snapshot.handle))
    self.assert_error(ErrorCode.CAPABILITY_UNKNOWN,
                      lambda: self.resolver(context=self.context).freeze(self.a))
    self.assertEqual(snapshot.metadata_dict()["capability_bindings"]["prepare"]["version"], "1.0.0")

  def test_environment_capture_detects_actual_installed_byte_change(self):
    package = self.root / "installed"
    package.mkdir()
    module = package / "capability.py"
    module.write_text("value = 1\n")
    packages = {"example": InstalledComponent("1.0.0", BLUE, package)}
    measured = capture_environment(BLUE, packages)
    self.assertEqual(capture_environment(BLUE, packages), measured)
    self.write("a.json", "root")
    resolver = StaticResolver(
        StaticCatalog(self.source, {self.a: "a.json"}), self.store,
        lambda: replace(self.context, environment_fingerprint=capture_environment(BLUE, packages)),
    )
    frozen = resolver.freeze(self.a)
    module.write_text("value = 2\n")
    changed = capture_environment(BLUE, packages)
    self.assertNotEqual(measured, changed)
    self.assert_error(ErrorCode.DIGEST_MISMATCH, lambda: resolver.restore(frozen.handle))

  def test_rename_failure_leaves_no_published_snapshot_and_retry_is_safe(self):
    self.write("a.json", "root")
    with mock.patch("lightflow.extensions.storage.definition_store.os.rename",
                    side_effect=OSError("simulated interrupted publish")):
      self.assert_error(ErrorCode.STATE_CONFLICT, lambda: self.resolver().freeze(self.a))
    published = self.root / "state" / "extension" / "definitions"
    self.assertEqual(list(published.glob("sha256:*")), [])
    self.assertEqual(list(published.glob(".pending-*")), [])
    self.assertEqual(self.resolver().freeze(self.a).manifest_dict()["name"], "root")

  def test_concurrent_writers_observe_one_complete_snapshot(self):
    self.write("a.json", "root")
    with ThreadPoolExecutor(max_workers=4) as pool:
      results = list(pool.map(lambda _: self.resolver().freeze(self.a), range(8)))
    self.assertTrue(all(item.handle == results[0].handle for item in results))
    self.assertEqual(self.resolver().restore(results[0].handle).manifest_dict()["name"], "root")
    result_dir = self.root / "state" / "extension" / "definitions"
    self.assertEqual(len(list(result_dir.glob("sha256:*"))), 1)

  def test_subprocess_killed_before_rename_never_publishes_partial_snapshot(self):
    self.write("a.json", "root")
    marker = self.root / "rename-ready"
    child_code = """
import signal
import sys
from pathlib import Path
from unittest.mock import patch
from lightflow.extensions.composition.resolver import StaticCatalog, StaticResolver
from lightflow.extensions.contracts import WorkflowReference
from lightflow.extensions.storage.definition_store import DefinitionStore, FreezeContext

root = Path(sys.argv[1])
reference = WorkflowReference("A", "1.0.0")
context = FreezeContext(sys.argv[2], sys.argv[3], "1.0.0", sys.argv[2])
resolver = StaticResolver(StaticCatalog(root / "catalog", {reference: "a.json"}),
                          DefinitionStore(root / "state"), lambda: context)

def before_rename(*args):
    (root / "rename-ready").touch()
    signal.pause()

with patch("lightflow.extensions.storage.definition_store.os.rename", before_rename):
    resolver.freeze(reference)
"""
    child = subprocess.Popen([sys.executable, "-B", "-c", child_code, str(self.root), BLUE, GREEN])
    try:
      deadline = time.monotonic() + 10
      while not marker.exists() and child.poll() is None and time.monotonic() < deadline:
        time.sleep(0.01)
      self.assertTrue(marker.exists(), f"child did not reach rename, exit={child.poll()}")
      child.kill()
      self.assertEqual(child.wait(timeout=10), -signal.SIGKILL)
      result_dir = self.root / "state" / "extension" / "definitions"
      self.assertEqual(list(result_dir.glob("sha256:*")), [])
      self.assertEqual(len(list(result_dir.glob(".pending-*"))), 1)
      result = self.resolver().freeze(self.a)
      self.assertEqual(self.resolver().restore(result.handle).manifest_dict()["name"], "root")
    finally:
      if child.poll() is None:
        child.kill()
        child.wait(timeout=10)

  def test_explicit_root_freeze_binds_plan_source(self):
    self.write("a.json", "root", self.b)
    self.write("b.json", "child")
    resolver = self.resolver()
    definition = resolver.catalog.read(self.a)
    root = resolver.freeze_manifest("generated", definition, source_plan_digest=BLUE)
    other = resolver.freeze_manifest("generated", definition, source_plan_digest=GREEN)
    self.assertEqual(root.handle.source_plan_digest, BLUE)
    self.assertNotEqual(root.handle.definition_digest, other.handle.definition_digest)
    self.assertIsNone(root.metadata_dict()["definition_version"])
    self.assertIsNone(root.child_handle("call_0").source_plan_digest)
