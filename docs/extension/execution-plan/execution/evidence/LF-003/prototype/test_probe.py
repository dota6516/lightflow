"""Reproduce LF-003 in isolated temporary directories and fresh processes."""

import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

PROBE = Path(__file__).with_name("probe.py")
SSH = shutil.which("ssh-keygen")
ROOT = "lf003-root"


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


class PrototypeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="lf003-", dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.public = self.work / "allowed_signers"
        self.signing = self.work / "synthetic-signer"
        self.signing.mkdir(mode=0o700)
        self.key = self.signing / "fixture"
        self.env = dict(os.environ, LIGHTFLOW_STATE_DIR=str(self.work / "native"),
                        LIGHTFLOW_NOTIFY="off", LIGHTFLOW_OPERATOR="lf003-fixture")
        self.shell(0, [SSH, "-q", "-t", "ed25519", "-N", "", "-f", str(self.key)])
        self.public.write_text("lf003-reviewer " + self.key.with_suffix(".pub").read_text())
        self.assertEqual(self.key.stat().st_mode & 0o777, 0o600)
        self.response_path = self.work / "response.json"

    def shell(self, expected, command, **kwargs):
        print(f"$ {shlex.join(command)}", flush=True)
        result = subprocess.run(command, env=self.env, capture_output=True, text=True,
                                timeout=15, check=False, **kwargs)
        print(result.stdout + result.stderr, end="", flush=True)
        print(f"exit_code={result.returncode} expected={expected}", flush=True)
        self.assertEqual(result.returncode, expected)
        return result.stdout

    def cli(self, expected, *arguments):
        command = [sys.executable, "-B", str(PROBE), "--work", str(self.work), *arguments]
        output = self.shell(expected, command)
        if expected == -signal.SIGKILL:
            return None
        return json.loads(output.splitlines()[-1])

    def start(self, expected=2, *extra):
        return self.cli(expected, "start", *extra)

    def write_response(self, checkpoint, *, signed=True, signing_key=None, **changes):
        body = {
            **checkpoint,
            "response_id": "fixture-response",
            "resolution": "APPROVE",
            "payload": {"note": "fixture only"},
            "expires_at": int(time.time()) + 120,
            **changes,
        }
        packet = {"body": body}
        if signed:
            statement = self.signing / "decision.json"
            statement.write_bytes(encode(body))
            signature = statement.with_suffix(".json.sig")
            signature.unlink(missing_ok=True)
            self.shell(0, [SSH, "-Y", "sign", "-f", str(signing_key or self.key),
                           "-n", "lightflow-lf003", str(statement)])
            packet["signature"] = signature.read_text()
        self.response_path.write_bytes(encode(packet))
        return packet

    def resume(self, expected, *arguments):
        return self.cli(expected, "resume", str(self.response_path), "--fixture-approval", *arguments)

    def passports(self):
        return {path.parent.name.removeprefix("lightflow_state_"): path
                for path in (self.work / "native").glob("*/passport.json")}

    def hashed_state(self):
        all_files = {**self.passports(), "sidecar": self.work / "state.json"}
        return {name: hashlib.sha256(path.read_bytes()).hexdigest()
                for name, path in all_files.items()}

    def statuses(self, instance):
        return {stamp["stage_name"]: stamp["status"]
                for stamp in json.loads(self.passports()[instance].read_bytes())["stamps"]}

    def capture(self, name):
        directory = os.environ.get("LF003_CAPTURE_DIR")
        if directory is None:
            return
        destination = Path(directory) / name
        destination.mkdir(parents=True, exist_ok=False)
        for instance, path in self.passports().items():
            shutil.copyfile(path, destination / f"{instance}.passport.json")
        shutil.copyfile(self.work / "state.json", destination / "sidecar.json")

    def assert_completed(self, completed, checkpoint):
        self.assertEqual(completed["state"], "COMPLETED")
        leaf = checkpoint["instance_id"]
        mid = checkpoint["path"][2]
        self.assertEqual(set(self.passports()), {ROOT, mid, leaf})
        self.assertEqual(self.statuses(ROOT), {"call": "COMPLETED", "after": "COMPLETED"})
        self.assertEqual(self.statuses(mid), {"call": "COMPLETED", "after": "COMPLETED"})
        self.assertEqual(self.statuses(leaf), {"review": "COMPLETED", "produce": "COMPLETED"})
        persisted = json.loads(self.passports()[ROOT].read_bytes())
        self.assertEqual(persisted["payload"]["outputs"]["after"], {"value": "fixture only"})
        self.assertNotIn("note", persisted["payload"])
        self.assertNotIn("approved", persisted["payload"])
        self.assertNotIn("value", persisted["payload"]["outputs"]["call"]["invocation"])
        for instance, name in [(ROOT, "call"), (mid, "call"), (leaf, "review")]:
            passport = json.loads(self.passports()[instance].read_bytes())
            completed_stamps = [s for s in passport["stamps"]
                                if s["stage_name"] == name and s["status"] == "COMPLETED"]
            self.assertEqual(len(completed_stamps), 1)
        self.assertEqual((self.work / "effect.log").read_text().splitlines(), ["performed"])

    def test_nested_pause_root_resume_and_deduplication(self):
        paused = self.start()
        self.assertEqual(paused["state"], "WAITING_CHILD")
        cp = paused["checkpoint"]
        leaf, mid = cp["instance_id"], cp["path"][2]
        self.assertEqual(cp["path"], [ROOT, "call", mid, "call", leaf, "review"])
        self.assertEqual(self.statuses(ROOT), {"call": "PAUSED"})
        self.assertEqual(self.statuses(mid), {"call": "PAUSED"})
        self.assertEqual(self.statuses(leaf), {"review": "PAUSED"})
        self.capture("nested-paused")
        before = self.hashed_state()
        self.assertEqual(self.cli(2, "status"), paused)
        self.assertEqual(self.cli(2, "start"), paused)
        self.cli(2, "probe-rearm")
        for operation, instance in [("resume", ROOT), ("resume", leaf),
                                    ("start", ROOT), ("status", ROOT), ("cleanup", leaf)]:
            guarded = self.cli(1, "native-entry", operation, instance)
            self.assertEqual(guarded["code"], "LF_PERMISSION_DENIED")
        response = [
            ({"signed": False}, "LF_APPROVAL_REQUIRED"),
            ({"revision": cp["revision"] - 1}, "LF_CHECKPOINT_STALE"),
            ({"root_id": "other-root"}, "LF_CHECKPOINT_STALE"),
            ({"checkpoint_id": "wrong-leaf"}, "LF_CHECKPOINT_STALE"),
            ({"payload": {"note": 1}}, "LF_SCHEMA_INVALID"),
            ({"expires_at": 1}, "LF_APPROVAL_REQUIRED"),
        ]
        for changes, code in response:
            with self.subTest(changes=changes):
                self.write_response(cp, **changes)
                self.assertEqual(self.resume(1)["code"], code)
                self.assertEqual(self.hashed_state(), before)
        packet = self.write_response(cp)
        packet["body"]["payload"]["note"] = "changed after signing"
        self.response_path.write_bytes(encode(packet))
        self.assertEqual(self.resume(1)["code"], "LF_APPROVAL_REQUIRED")
        self.assertEqual(self.hashed_state(), before)
        wrong_key = self.signing / "other-fixture"
        self.shell(0, [SSH, "-q", "-t", "ed25519", "-N", "", "-f", str(wrong_key)])
        self.write_response(cp, signing_key=wrong_key)
        self.assertEqual(self.resume(1)["code"], "LF_APPROVAL_REQUIRED")
        self.assertEqual(self.hashed_state(), before)
        self.write_response(cp)
        pinned = self.public.read_bytes()
        self.public.unlink()
        self.assertEqual(self.resume(1)["code"], "LF_APPROVAL_REQUIRED")
        self.assertEqual(self.hashed_state(), before)
        self.public.write_bytes(pinned)
        # Protected mode stays closed even for a valid same-UID fixture signature.
        self.assertEqual(self.cli(1, "resume", str(self.response_path))["code"], "LF_APPROVAL_REQUIRED")
        self.assertEqual(self.hashed_state(), before)
        completed = self.resume(0)
        self.assert_completed(completed, cp)
        self.capture("nested-completed")
        after = self.hashed_state()
        self.assertEqual(self.resume(0), completed)
        self.write_response(cp, payload={"note": "different replay"})
        self.assertEqual(self.resume(1)["code"], "LF_CHECKPOINT_STALE")
        self.assertEqual(self.hashed_state(), after)

    def test_start_kill_before_reservation_after_reservation_and_after_creation(self):
        for window, expected_passports in [("before_reservation", 0), ("prepared", 1),
                                           ("child_created", 2)]:
            with self.subTest(window=window):
                self.start(-signal.SIGKILL, "--kill-at", window)
                self.assertEqual(len(self.passports()), expected_passports)
                if window != "before_reservation":
                    before = json.loads((self.work / "state.json").read_bytes())
                    binding = before["links"][0]["child"]
                else:
                    binding = None
                paused = self.start()
                cp = paused["checkpoint"]
                if binding:
                    self.assertEqual(cp["path"][2], binding)
                self.assertEqual(len(self.passports()), 3)
                self.assertEqual(self.cli(2, "status"), paused)
                shutil.rmtree(self.work / "native")
                (self.work / "state.json").unlink()
                (self.work / "definitions").rename(self.work / f"definitions-{window}")

    def test_kill_at_response_intent(self):
        cp = self.start()["checkpoint"]
        self.write_response(cp)
        self.resume(-signal.SIGKILL, "--kill-at", "response_intent")
        self.assertEqual(self.statuses(cp["instance_id"]), {"review": "PAUSED"})
        self.assert_completed(self.resume(0), cp)

    def test_kill_after_native_approval_saved(self):
        cp = self.start()["checkpoint"]
        self.write_response(cp)
        self.resume(-signal.SIGKILL, "--kill-at", "gate_saved")
        self.assertEqual(self.statuses(cp["instance_id"]), {"review": "COMPLETED"})
        self.assert_completed(self.resume(0), cp)

    def test_kill_on_both_sides_of_parent_commit(self):
        cp = self.start()["checkpoint"]
        self.write_response(cp)
        self.resume(-signal.SIGKILL, "--kill-at", "result_ready")
        mid = cp["path"][2]
        self.assertEqual(self.statuses(mid), {"call": "PAUSED"})
        self.resume(-signal.SIGKILL, "--kill-at", "parent_saved")
        self.assertEqual(self.statuses(mid), {"call": "COMPLETED"})
        self.assert_completed(self.resume(0), cp)

    def test_unknown_effect_blocks_without_redispatch(self):
        cp = self.start()["checkpoint"]
        self.write_response(cp)
        self.resume(-signal.SIGKILL, "--kill-at", "unknown_effect")
        self.assertEqual(self.statuses(cp["instance_id"]), {"review": "COMPLETED", "produce": "PENDING"})
        self.assertEqual((self.work / "effect.log").read_text(), "performed\n")
        before = self.hashed_state()
        for operation in [("status",), ("resume", str(self.response_path), "--fixture-approval")]:
            blocked = self.cli(1, *operation)
            self.assertEqual(blocked["state"], "NEEDS_RECONCILIATION")
            self.assertEqual(blocked["code"], "LF_EFFECT_UNKNOWN")
        self.assertEqual(self.hashed_state(), before)
        self.assertEqual((self.work / "effect.log").read_text(), "performed\n")
        self.capture("unknown-effect")

    def test_conflicting_parent_commit_needs_reconciliation(self):
        cp = self.start()["checkpoint"]
        self.write_response(cp)
        self.resume(-signal.SIGKILL, "--kill-at", "parent_saved")
        parent = self.passports()[cp["path"][2]]
        decoded = json.loads(parent.read_bytes())
        decoded["payload"]["outputs"]["call"]["invocation"]["result_digest"] = "unexpected"
        parent.write_bytes(encode(decoded))
        before = self.hashed_state()
        self.assertEqual(self.resume(1)["code"], "LF_STATE_CONFLICT")
        self.assertEqual(self.cli(1, "status")["state"], "NEEDS_RECONCILIATION")
        self.assertEqual(self.hashed_state(), before)
        self.assertEqual(self.statuses(ROOT), {"call": "PAUSED"})
        self.capture("conflicting-parent")

    def test_bad_frozen_definition_and_environment(self):
        cp = self.start()["checkpoint"]
        self.write_response(cp)
        before = self.hashed_state()
        with self.subTest(input="Python environment differs"):
            self.env["LF003_TEST_ENV_CHANGE"] = "changed"
            self.assertEqual(self.resume(1)["code"], "LF_DIGEST_MISMATCH")
            del self.env["LF003_TEST_ENV_CHANGE"]
        frozen = next((self.work / "definitions").glob("*.json"))
        frozen.write_bytes(frozen.read_bytes() + b"\n")
        self.assertEqual(self.resume(1)["code"], "LF_DIGEST_MISMATCH")
        self.assertEqual(self.hashed_state(), before)

    def test_missing_or_malformed_state_never_reinitializes(self):
        self.start()
        sidecar = self.work / "state.json"
        sidecar.write_text("{")
        before = self.hashed_state()
        self.assertEqual(self.start(1)["code"], "LF_STATE_CORRUPT")
        self.assertEqual(self.hashed_state(), before)
        sidecar.unlink()
        before = {name: path.read_bytes() for name, path in self.passports().items()}
        self.assertEqual(self.start(1)["code"], "LF_STATE_CORRUPT")
        self.assertEqual({name: path.read_bytes() for name, path in self.passports().items()}, before)

    def test_live_root_and_native_locks_are_released_before_pause(self):
        paused = self.start()
        cp = paused["checkpoint"]
        for lock in ("root", cp["instance_id"]):
            with self.subTest(lock=lock):
                command = [sys.executable, "-B", str(PROBE), "--work", str(self.work),
                           "hold-lock", lock]
                with subprocess.Popen(command, env=self.env, stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, text=True) as holder:
                    try:
                        result = holder.stdout.readline().strip()
                        self.assertEqual(result, "lock-ready")
                        before = self.hashed_state()
                        self.assertEqual(self.cli(4, "status")["code"], "LF_STATE_CONFLICT")
                        self.assertEqual(self.hashed_state(), before)
                    finally:
                        holder.communicate("release\n", timeout=10)
        self.assertEqual(self.cli(2, "status"), paused)
        self.write_response(cp)
        self.assert_completed(self.resume(0), cp)

    def test_structure_check_does_not_import_business_action(self):
        checked = self.cli(0, "check")
        self.assertEqual(checked["stage_orders"],
                         [["call", "after"], ["call", "after"], ["review", "produce"]])
        self.assertEqual(self.cli(1, "check", "--invalid")["code"], "LF_SCHEMA_INVALID")
        self.assertFalse((self.work / "business-import.log").exists())
        self.assertFalse(self.passports())
        self.start()
        self.assertFalse((self.work / "business-import.log").exists())
        cp = self.cli(2, "status")["checkpoint"]
        self.write_response(cp)
        self.resume(0)
        self.assertTrue((self.work / "business-import.log").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
