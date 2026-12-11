"""Characterize pinned Lightflow through native compiler and CLI entry points."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from lightflow import engine, lib, schema


class NativeContractsTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix="lf002-contract-")
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.state = self.work / "state"
        self.env = os.environ.copy()
        self.env.update(
            LIGHTFLOW_STATE_DIR=str(self.state),
            LIGHTFLOW_OPERATOR="LF-002-fixture",
        )
        self.env.pop("LIGHTFLOW_ALLOWED_IMPORT_PREFIXES", None)
        self.manifest = self.work / "lightflow.json"
        self.passport = self.state / "lightflow_state_sample" / "passport.json"

    def write_manifest(self, stages, *, actions=None, **fields):
        definition = {
            "name": "lf002_contract",
            "actions": actions or {},
            "stages": stages,
            **fields,
        }
        self.manifest.write_text(json.dumps(definition, indent=2), encoding="utf-8")

    def cli(self, expected, operation, *flags, explicit_manifest=False):
        command = [sys.executable, "-B", "-m", "lightflow", operation, "--log_id=sample"]
        if explicit_manifest:
            command.append(f"--lightflow={self.manifest}")
        command.extend(flags)
        print(f"[LIGHTFLOW_STATE_DIR={self.state}] {shlex.join(command)}", flush=True)
        result = subprocess.run(
            command, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, timeout=30, check=False,
        )
        print(result.stdout, end="")
        print(f"exit_code={result.returncode} expected={expected}", flush=True)
        self.assertEqual(result.returncode, expected)
        return result.stdout

    def stage_statuses(self):
        passport = json.loads(self.passport.read_bytes())
        statuses = {stamp["stage_name"]: stamp["status"] for stamp in passport["stamps"]}
        print(f"latest_stamps={json.dumps(statuses, sort_keys=True)}", flush=True)
        return statuses

    @staticmethod
    def gate(name, **settings):
        return {
            "name": name,
            "operator_action": {
                "instructions": "'Native test fixture only: return a text note.'",
                "json_schema": {
                    "type": "object",
                    "properties": {"note": {"type": "string"}},
                    "required": ["note"],
                    "additionalProperties": False,
                },
            },
            **settings,
        }

    def test_load_and_compile_skip_import_but_dry_run_imports_and_simulates(self):
        marker_module = """from pathlib import Path

events = Path(__file__).with_suffix(".marker")
events.write_text("import")

def simulate(payload, *, dry_run=False):
    assert dry_run and payload["dry_run"] is True
    events.write_text(events.read_text() + ",simulate")
    return {"value": 42}
"""
        import_only_module = """from pathlib import Path

events = Path(__file__).with_suffix(".marker")
events.write_text("import")

def ordinary(payload):
    events.write_text(events.read_text() + ",called")
    raise AssertionError("dry_run must not call this function")
"""
        (self.work / "simulate_action.py").write_text(marker_module, encoding="utf-8")
        (self.work / "import_action.py").write_text(import_only_module, encoding="utf-8")
        self.write_manifest(
            [
                {"name": "simulated", "python_action": "simulate"},
                {"name": "import_only", "python_action": "plain"},
            ],
            actions={"simulate": "simulate_action.simulate", "plain": "import_action.ordinary"},
        )
        print("engine.load_lightflow -> LightflowEngine.compile", flush=True)
        runner = engine.LightflowEngine(
            engine.load_lightflow(str(self.manifest)), lightflow_path=str(self.manifest)
        )
        self.assertEqual(runner.compile(), ["simulated", "import_only"])
        self.assertEqual(list(self.work.glob("*.marker")), [])

        self.cli(0, "dry_run", explicit_manifest=True)
        self.assertEqual((self.work / "simulate_action.marker").read_text(), "import,simulate")
        self.assertEqual((self.work / "import_action.marker").read_text(), "import")
        self.assertFalse(self.passport.exists())
        print("compile markers: none; dry_run markers: import,simulate / import; no Passport")

    def test_native_loader_rejects_extension_fields(self):
        for field, stages, root_fields in [
            ("extension_version", [self.gate("review")], {"extension_version": 1}),
            ("workflow_action", [{"name": "call", "workflow_action": {}}], {}),
        ]:
            with self.subTest(field=field):
                self.write_manifest(stages, **root_fields)
                output = self.cli(1, "start", explicit_manifest=True)
                self.assertIn(f"Unknown field '{field}'", output)
                self.assertFalse(self.passport.exists())

    def test_pause_blocks_dependents_and_preserves_native_trigger_rules(self):
        (self.work / "record_action.py").write_text(
            "def record(payload, label):\n    return {'last_label': label}\n", encoding="utf-8"
        )
        (self.work / "forbidden_action.py").write_text(
            "raise AssertionError('this module must never be imported')\n", encoding="utf-8"
        )
        self.write_manifest(
            [
                self.gate("review"),
                {
                    "name": "disabled", "run_if": "false", "python_action": "forbidden",
                },
                {
                    "name": "success_only", "run_after": ["disabled"], "python_action": "forbidden",
                },
                {
                    "name": "join", "run_after": ["disabled"], "trigger_rule": "NONE_FAILED",
                    "python_action": {"action_id": "record", "static_kwargs": {"label": "join"}},
                },
                {
                    "name": "after_review", "run_after": ["review"], "trigger_rule": "ALL_DONE",
                    "python_action": "forbidden",
                },
            ],
            actions={"record": "record_action.record", "forbidden": "forbidden_action.never"},
        )
        self.cli(2, "start", explicit_manifest=True)
        self.assertEqual(
            self.stage_statuses(),
            {"review": "PAUSED", "disabled": "SKIPPED", "success_only": "SKIPPED", "join": "COMPLETED"},
        )
        self.assertEqual(
            json.loads(self.passport.read_bytes())["payload"]["outputs"],
            {"join": {"last_label": "join"}},
        )

    def test_gate_responses_across_processes_and_same_id_lock(self):
        self.write_manifest([self.gate("one"), self.gate("two", run_after=["one"])])
        self.cli(2, "start", explicit_manifest=True)
        self.assertEqual(self.stage_statuses(), {"one": "PAUSED"})
        initial = self.passport.read_bytes()

        with lib.PassportManager(str(self.passport.parent)).lock():
            self.cli(4, "status")
            self.cli(4, "resume", "--stage=one", '--payload={"note":"fixture"}')
        self.assertEqual(self.passport.read_bytes(), initial)

        self.cli(2, "resume")
        self.cli(1, "resume", "--stage=missing", '--payload={"note":"fixture"}')
        self.cli(1, "resume", "--stage=one", '--payload={"note":42}')
        self.assertEqual(self.passport.read_bytes(), initial)

        self.cli(2, "resume", "--stage=one", '--payload={"note":"fixture"}')
        self.assertEqual(self.stage_statuses(), {"one": "COMPLETED", "two": "PAUSED"})
        between_gates = self.passport.read_bytes()
        self.cli(2, "resume", "--stage=one", '--payload={"note":"stale fixture"}')
        self.assertEqual(self.passport.read_bytes(), between_gates)

        self.cli(0, "resume", "--stage=two", '--payload={"note":"fixture"}')
        self.assertEqual(self.stage_statuses(), {"one": "COMPLETED", "two": "COMPLETED"})
        terminal = self.passport.read_bytes()
        self.cli(0, "resume", "--stage=two", '--payload={"note":"duplicate fixture"}')
        self.assertEqual(self.passport.read_bytes(), terminal)
        self.assertEqual(json.loads(terminal)["payload"]["outputs"]["two"]["note"], "fixture")

    def test_pending_checkpoint_and_failed_stage_rearm(self):
        (self.work / "repair_action.py").write_text(
            "def repair(payload):\n"
            "    if not payload.get('repaired'):\n"
            "        raise RuntimeError('synthetic failure')\n"
            "    return {'result': 42}\n",
            encoding="utf-8",
        )
        self.write_manifest(
            [{"name": "work", "python_action": "repair"}],
            actions={"repair": "repair_action.repair"},
        )
        runner = engine.LightflowEngine(
            engine.load_lightflow(str(self.manifest)), lightflow_path=str(self.manifest)
        )
        self.assertEqual(runner.compile(), ["work"])
        snapshots = []
        passport = runner.execute_stage("work", schema.Passport(), save_callback=lambda p: snapshots.append(p.to_dict()))
        self.assertEqual([s["status"] for s in snapshots[0]["stamps"]], ["PENDING"])
        self.assertEqual([s["status"] for s in passport.to_dict()["stamps"]], ["PENDING", "FAILED"])
        print("execute_stage callback sees PENDING before action, caller sees FAILED")

        self.cli(1, "start", explicit_manifest=True)
        self.cli(0, "resume", "--stage=work", '--payload={"repaired":true}')
        stages = json.loads(self.passport.read_bytes())["stamps"]
        self.assertEqual([stamp["status"] for stamp in stages], [
            "PENDING", "FAILED", "PENDING", "PENDING", "COMPLETED",
        ])
        self.assertEqual(json.loads(self.passport.read_bytes())["payload"]["result"], 42)
        print("failed Passport re-arm appends PENDING, then execution appends PENDING/COMPLETED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
