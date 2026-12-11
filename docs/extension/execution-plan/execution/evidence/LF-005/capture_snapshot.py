"""Capture a synthetic definition closure using the newly installed wheel."""

import json
from pathlib import Path
import shutil
import sys

from lightflow.extensions.composition import resolver
from lightflow.extensions.contracts import WorkflowReference
from lightflow.extensions.storage import definition_store, fingerprint


def main(installed: Path, scratch: Path, output: Path) -> None:
    for module in (resolver, definition_store, fingerprint):
        module_path = Path(module.__file__)
        assert module_path.is_relative_to(installed), module_path
        print(f"wheel_source={module_path}")
    root = WorkflowReference("parent", "1.0.0")
    child = WorkflowReference("child", "1.0.0")
    source = scratch / "catalog"
    source.mkdir()
    (source / "child.json").write_text(json.dumps({
        "name": "child",
        "stages": [{"name": "task", "operator_action": {"instructions": "'Fixture only'"}}],
    }))
    (source / "parent.json").write_text(json.dumps({
        "name": "parent",
        "extension_version": 1,
        "stages": [{"name": "call", "workflow_action": {
            "workflow": {"id": child.id, "version": child.version},
        }}],
    }))
    digest = definition_store.content_digest
    store = definition_store.DefinitionStore(scratch / "state")
    deployment = definition_store.FreezeContext(
        digest({"registry": "synthetic-empty"}), digest({"policy": "synthetic-fixture"}), "1.0.0",
        fingerprint.capture_environment(digest({"build": "synthetic-local"}), {}),
    )
    engine = resolver.StaticResolver(
        resolver.StaticCatalog(source, {root: "parent.json", child: "child.json"}),
        store, lambda: deployment,
    )
    frozen = engine.freeze(root)
    (source / "parent.json").unlink()
    (source / "child.json").unlink()
    restored = engine.restore(frozen.handle)
    assert restored.manifest_dict()["name"] == "parent"
    restored_child = engine.restore(restored.child_handle("call"))
    assert restored_child.manifest_dict()["name"] == "child"
    output = output / "sample-closure"
    output.mkdir()
    for name, snapshot in (("parent", restored), ("child", restored_child)):
        destination = output / name
        shutil.copytree(store.root / snapshot.handle.definition_digest, destination)
        (destination / "handle.json").write_text(json.dumps(snapshot.handle.to_dict(), indent=2) + "\n")
        print(f"{name} snapshot={snapshot.handle.definition_digest}")
    print("PASS: installed wheel froze and restored an offline static closure after source removal")


if __name__ == "__main__":
    main(*(Path(argument) for argument in sys.argv[1:]))
