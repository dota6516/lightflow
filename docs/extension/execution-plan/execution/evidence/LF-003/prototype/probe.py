"""Disposable LF-003 seam test. Accepts only the fixed synthetic workflow."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
from importlib.metadata import distributions
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from lightflow import engine, lib, payload, schema, state

ROOT = "lf003-root"
STAMP = schema.StampStatus
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {"note": {"type": "string", "minLength": 1, "maxLength": 64}},
    "required": ["note"],
    "additionalProperties": False,
}
ROLES = ("root", "middle", "leaf")
BINDING = "_lf003_binding"
SOURCE = Path(__file__).resolve()
NATIVE = Path(engine.__file__).resolve().parent
INPUT = {"sample": "LF-003 synthetic fixture"}
NAMESPACE = "lightflow-lf003"


class Refused(Exception):
    def __init__(self, code, *, reconcile=False):
        self.code = code
        self.reconcile = reconcile


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def digest(value):
    return sha256(canonical(value))


def read_json(path):
    try:
        def unique(pairs):
            value = dict(pairs)
            if len(value) != len(pairs):
                raise ValueError("duplicate JSON key")
            return value
        return json.loads(path.read_bytes(), object_pairs_hook=unique)
    except (OSError, ValueError) as err:
        raise Refused("LF_STATE_CORRUPT", reconcile=True) from err


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(canonical(value))
            output.flush()
            os.fsync(output.fileno())
            os.replace(temporary, path)
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            temporary.unlink(missing_ok=True)


def environment():
    return digest({
        "python": platform.python_version(),
        "os": platform.system(),
        "arch": platform.machine(),
        "native": {p.name: sha256(p.read_bytes()) for p in sorted(NATIVE.glob("*.py"))},
        "installed": sorted((p.metadata["Name"], p.version) for p in distributions()
                            if p.metadata["Name"]),
        "fixture": {p.name: sha256(p.read_bytes()) for p in
                    [SOURCE, SOURCE.with_name("fixture_actions.py")]},
        "test_environment_change": os.environ.get("LF003_TEST_ENV_CHANGE"),
    })


def manifest(role):
    if role == "leaf":
        return {
            "name": "lf003_leaf",
            "actions": {"produce": "fixture_actions.produce"},
            "stages": [
                {"name": "review", "operator_action": {
                    "instructions": "'Synthetic fixture approval only through the root probe.'",
                    "json_schema": REVIEW_SCHEMA,
                }},
                {"name": "produce", "run_after": ["review"], "python_action": "produce"},
            ],
        }
    return {
        "name": f"lf003_{role}",
        "actions": {
            "call": "fixture_actions.call_sentinel",
            "after": "fixture_actions.downstream",
        },
        "stages": [
            {"name": "call", "python_action": "call"},
            {"name": "after", "run_after": ["call"], "trigger_rule": "ALL_DONE",
             "python_action": "after"},
        ],
    }


def validate_fixture_schema(contract):
    # Strict allowlist of one shape for this experiment, not a general Schema compiler.
    if contract != REVIEW_SCHEMA:
        raise Refused("LF_SCHEMA_INVALID")


def validate_response_value(value):
    if not isinstance(value, dict) or value.keys() != {"note"}:
        raise Refused("LF_SCHEMA_INVALID")
    if not isinstance(value["note"], str) or not 1 <= len(value["note"]) <= 64:
        raise Refused("LF_SCHEMA_INVALID")


def latest(passport, name):
    return next((s for s in reversed(passport.stamps) if s.stage_name == name), None)


def stage_status(passport, name):
    stamp = latest(passport, name)
    return stamp.status if stamp else None


def output_of(passport, stage):
    return payload.payload_to_dict(passport.payload).get("outputs", {}).get(stage)


class WaitingEngine(engine.LightflowEngine):
    def _execute_python_stage(self, stage_name, stage, passport, payload_dict):
        if stage_name == "call":
            engine.add_stamp(passport, "call", STAMP.PAUSED, "LF-003 WAITING_CHILD")
            raise engine.OperatorActionSuspended("LF-003 synthetic child wait")
        return super()._execute_python_stage(stage_name, stage, passport, payload_dict)


class Experiment(lib.LightflowRunnerCLI):
    def __init__(self, work, kill_at=None):
        self.work = work
        self.kill_at = kill_at
        self.sidecar = work / "state.json"
        self.definitions = work / "definitions"
        self.signers = work / "allowed_signers"
        self.held = []
        self.record = None

    def kill(self, window):
        if self.kill_at == window:
            print(f"inject SIGKILL at {window}", flush=True)
            os.kill(os.getpid(), signal.SIGKILL)

    @contextmanager
    def root_lock(self):
        assert not self.held
        fd = os.open(self.work / "root.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.held.append("root")
            try:
                yield
            finally:
                assert self.held.pop() == "root"
        finally:
            os.close(fd)

    def manager(self, instance):
        held = self.held

        class TracedManager(state.PassportManager):
            @contextmanager
            def lock(self, exclusive=True, **kwargs):
                assert held == ["root"], "root lock then exactly one native lock"
                with super().lock(exclusive=exclusive, **kwargs):
                    held.append(instance)
                    if exclusive:
                        print(f"lock root -> native {instance}", flush=True)
                    try:
                        yield
                    finally:
                        assert held.pop() == instance
                        if exclusive:
                            print(f"unlock native {instance} (root retained)", flush=True)

        return TracedManager(instance)

    def snapshots(self):
        self.definitions.mkdir(mode=0o700, exist_ok=True)
        hashes = {}
        for role in ROLES:
            definition = manifest(role)
            content = canonical(definition)
            fingerprint = sha256(content)
            path = self.definitions / f"{fingerprint}.json"
            if not path.exists():
                atomic_json(path, definition)
            hashes[role] = fingerprint
        return hashes

    def load_state(self, initialize=False):
        if not self.sidecar.exists():
            if any((self.work / "native").glob("lightflow_state_*/passport.json")):
                raise Refused("LF_STATE_CORRUPT", reconcile=True)
            if not initialize:
                raise Refused("LF_STATE_CORRUPT", reconcile=True)
            self.kill("before_reservation")
            self.record = {
                "version": 1, "root_id": ROOT, "environment": environment(),
                "definitions": self.snapshots(), "input_digest": digest(INPUT),
                "signers": sha256(self.signers.read_bytes()), "links": [], "intent": None,
            }
            self.save()
        else:
            self.record = read_json(self.sidecar)
        if (self.record["version"] != 1 or self.record["root_id"] != ROOT or
                self.record["input_digest"] != digest(INPUT)):
            raise Refused("LF_STATE_CORRUPT", reconcile=True)
        if self.record["environment"] != environment():
            raise Refused("LF_DIGEST_MISMATCH", reconcile=True)
        for role in ROLES:
            self.definition_path(role)

    def save(self):
        assert self.held == ["root"]
        atomic_json(self.sidecar, self.record)

    def definition_path(self, role):
        fingerprint = self.record["definitions"][role]
        if fingerprint != digest(manifest(role)):
            raise Refused("LF_DIGEST_MISMATCH", reconcile=True)
        path = self.definitions / f"{fingerprint}.json"
        if not path.is_file() or path.is_symlink() or sha256(path.read_bytes()) != fingerprint:
            raise Refused("LF_DIGEST_MISMATCH", reconcile=True)
        return path

    def runner(self, instance, role):
        path = self.definition_path(role)
        return WaitingEngine(engine.load_lightflow(str(path)), str(path), log_id=instance)

    def binding(self, instance, role):
        return {
            "root_id": ROOT, "instance_id": instance, "input_digest": digest(INPUT),
            "definition_digest": self.record["definitions"][role],
        }

    def load_passport(self, manager, instance, role):
        assert self.held == ["root", instance]
        passport = manager.load_passport()
        if passport is not None:
            if (passport.lightflow_path != str(self.definition_path(role)) or
                    payload.payload_to_dict(passport.payload).get(BINDING) != self.binding(instance, role)):
                raise Refused("LF_STATE_CONFLICT", reconcile=True)
        return passport

    def loop(self, runner, passport, manager):
        try:
            self._execute_engine_loop(runner, runner.compile(), passport, manager)
        except engine.OperatorActionSuspended:
            pass

    def prepare_instance(self, instance, role, *, may_create):
        pm = self.manager(instance)
        with pm.lock():
            passport = self.load_passport(pm, instance, role)
            if passport is None:
                if not may_create:
                    raise Refused("LF_STATE_CORRUPT", reconcile=True)
                path = self.definition_path(role)
                passport = schema.Passport(lightflow_name=manifest(role)["name"], lightflow_path=str(path))
                engine.set_payload(passport.payload, {BINDING: self.binding(instance, role)})
                pm.save_passport(passport)
                if role != "root":
                    self.kill("child_created")
            first = "review" if role == "leaf" else "call"
            if stage_status(passport, first) in (None, STAMP.PENDING):
                # Only the fixed, side-effect-free wait dispatch may recover here.
                self.loop(self.runner(instance, role), passport, pm)
            if stage_status(passport, first) != STAMP.PAUSED:
                raise Refused("LF_STATE_CONFLICT", reconcile=True)

    def link(self, index, parent):
        links = self.record["links"]
        invocation = {"parent": parent, "stage": "call", "generation": 1}
        child = "lf003-" + digest(invocation)[:20]
        if len(links) == index:
            links.append({**invocation, "child": child, "phase": "PREPARED"})
            self.save()
            self.kill("prepared")
        link = links[index]
        if any(link[key] != val for key, val in {**invocation, "child": child}.items()):
            raise Refused("LF_STATE_CONFLICT", reconcile=True)
        return link

    def start_fixture(self):
        self.load_state(initialize=True)
        if self.record["intent"] or (self.record["links"] and
                                     self.record["links"][-1]["phase"] == "WAITING" and
                                     len(self.record["links"]) == 2):
            return self.projection()
        self.prepare_instance(ROOT, "root", may_create=not self.record["links"])
        parent = ROOT
        for index, role in enumerate(ROLES[1:]):
            link = self.link(index, parent)
            child = link["child"]
            self.prepare_instance(child, role, may_create=link["phase"] == "PREPARED")
            link["phase"] = "WAITING"
            self.save()
            parent = child
        return self.projection()

    def checkpoint(self):
        first, second = self.record["links"]
        leaf = second["child"]
        path = [ROOT, "call", first["child"], "call", leaf, "review"]
        return {
            "checkpoint_id": digest(path)[:24], "root_id": ROOT, "instance_id": leaf,
            "stage_id": "review", "path": path, "revision": 1, "kind": "human",
            "definition_digest": self.record["definitions"]["leaf"],
            "input_digest": self.record["input_digest"], "scope": "lf003-fixture",
        }

    def snapshot(self, instance, role):
        pm = self.manager(instance)
        with pm.lock(exclusive=False):
            passport = self.load_passport(pm, instance, role)
            if passport is None:
                raise Refused("LF_STATE_CORRUPT", reconcile=True)
            return passport

    def expected_parent_output(self, link, result):
        return {"invocation": {"child": link["child"], "result_digest": digest(result)},
                "result": result}

    def verify_parent(self, passport, link):
        status = stage_status(passport, "call")
        if status == STAMP.COMPLETED and link["phase"] in {"RESULT_READY", "PARENT_COMMITTED"}:
            actual = output_of(passport, "call")
            if actual != self.expected_parent_output(link, link["result"]):
                raise Refused("LF_STATE_CONFLICT", reconcile=True)
        elif status == STAMP.PAUSED and link["phase"] in {"WAITING", "RESULT_READY"}:
            if output_of(passport, "call") is not None or latest(passport, "after") is not None:
                raise Refused("LF_STATE_CONFLICT", reconcile=True)
        else:
            raise Refused("LF_STATE_CONFLICT", reconcile=True)

    def verify_leaf(self, passport, intent):
        if stage_status(passport, "produce") == STAMP.PENDING:
            raise Refused("LF_EFFECT_UNKNOWN", reconcile=True)
        gate = latest(passport, "review")
        if gate is None or gate.status not in {STAMP.PAUSED, STAMP.COMPLETED}:
            raise Refused("LF_STATE_CONFLICT", reconcile=True)
        if gate.status == STAMP.COMPLETED:
            if not intent or f"Note: {intent['receipt']}" not in gate.message:
                raise Refused("LF_STATE_CONFLICT", reconcile=True)
            if output_of(passport, "review") != {**intent["payload"], "approved": True,
                                                 "resolution": "APPROVE", "comment": intent["receipt"]}:
                raise Refused("LF_STATE_CONFLICT", reconcile=True)
        elif latest(passport, "produce") is not None or (intent and intent["consumed"]):
            raise Refused("LF_STATE_CONFLICT", reconcile=True)

    def projection(self):
        cp = self.checkpoint()
        first, second = self.record["links"]
        root = self.snapshot(ROOT, "root")
        middle = self.snapshot(first["child"], "middle")
        leaf = self.snapshot(second["child"], "leaf")
        self.verify_parent(root, first)
        self.verify_parent(middle, second)
        intent = self.record["intent"]
        self.verify_leaf(leaf, intent)
        if intent and intent["consumed"]:
            if (not all(link["phase"] == "PARENT_COMMITTED" for link in self.record["links"]) or
                    not all(stage_status(p, name) == STAMP.COMPLETED for p, name in
                            [(leaf, "produce"), (middle, "after"), (root, "after")])):
                raise Refused("LF_STATE_CONFLICT", reconcile=True)
            return 0, {"state": "COMPLETED", "root_id": ROOT, "child_ids": [first["child"], second["child"]]}
        return 2, {"state": "WAITING_CHILD", "checkpoint": cp}

    def verify_signature(self, packet):
        signature = packet.get("signature")
        if (type(packet["body"]["expires_at"]) is not int or
                packet["body"]["expires_at"] <= time.time() or not isinstance(signature, str) or
                not self.signers.is_file() or sha256(self.signers.read_bytes()) != self.record["signers"]):
            raise Refused("LF_APPROVAL_REQUIRED")
        with tempfile.NamedTemporaryFile(dir=self.work) as proof:
            proof.write(signature.encode())
            proof.flush()
            verification = subprocess.run(
                [shutil.which("ssh-keygen"), "-Y", "verify", "-f", str(self.signers),
                 "-I", "lf003-reviewer", "-n", NAMESPACE, "-s", proof.name],
                input=canonical(packet["body"]), capture_output=True, timeout=5, check=False,
            )
        if verification.returncode:
            raise Refused("LF_APPROVAL_REQUIRED")

    def _execute_engine_loop(self, runner, ordered_stages, passport, pm):
        # Native CLI resume calls this only after its gate completion save in the selected path.
        if latest(passport, "review") and stage_status(passport, "review") == STAMP.COMPLETED:
            self.kill("gate_saved")
        return super()._execute_engine_loop(runner, ordered_stages, passport, pm)

    def complete_leaf(self, instance, intent):
        pm = self.manager(instance)
        passport = self.snapshot(instance, "leaf")
        self.verify_leaf(passport, intent)
        if stage_status(passport, "review") == STAMP.PAUSED:
            # The patched reference is scoped to this subprocess and call. No core files change.
            with patch.object(lib, "PassportManager", lambda log_id: self.manager(log_id)):
                super().resume(log_id=instance, stage="review", resolution="APPROVE",
                               payload=intent["payload"], comment=intent["receipt"],
                               operator="lf003-fixture")
        elif stage_status(passport, "produce") is None:
            with pm.lock():
                passport = self.load_passport(pm, instance, "leaf")
                self.loop(self.runner(instance, "leaf"), passport, pm)
        passport = self.snapshot(instance, "leaf")
        self.verify_leaf(passport, intent)
        result = output_of(passport, "produce")
        if stage_status(passport, "produce") != STAMP.COMPLETED or result != {"value": intent["payload"]["note"]}:
            raise Refused("LF_STATE_CONFLICT", reconcile=True)
        return result

    def commit_parent(self, link, role, result):
        if link["phase"] == "WAITING":
            link.update(phase="RESULT_READY", result=result)
            self.save()
            self.kill("result_ready")
        if link["phase"] not in {"RESULT_READY", "PARENT_COMMITTED"} or link["result"] != result:
            raise Refused("LF_STATE_CONFLICT", reconcile=True)
        instance = link["parent"]
        pm = self.manager(instance)
        with pm.lock():
            passport = self.load_passport(pm, instance, role)
            self.verify_parent(passport, link)
            if stage_status(passport, "call") == STAMP.PAUSED:
                values = payload.payload_to_dict(passport.payload)
                payload.record_stage_outputs(values, "call", self.expected_parent_output(link, result))
                engine.set_payload(passport.payload, values)
                engine.add_stamp(passport, "call", STAMP.COMPLETED, "LF-003 committed child output")
                pm.save_passport(passport)
                self.kill("parent_saved")
            if stage_status(passport, "after") is None:
                self.loop(self.runner(instance, role), passport, pm)
            if stage_status(passport, "after") != STAMP.COMPLETED or output_of(passport, "after") != result:
                raise Refused("LF_STATE_CONFLICT", reconcile=True)
        link["phase"] = "PARENT_COMMITTED"
        self.save()
        return result

    def resume_fixture(self, path, fixture_approval):
        self.load_state()
        before = self.projection()
        if not fixture_approval:
            # This test environment cannot attest independent custody or worker isolation.
            raise Refused("LF_APPROVAL_REQUIRED")
        packet = read_json(path)
        body = packet["body"]
        packet_digest = digest(packet)
        intent = self.record["intent"]
        if intent:
            if intent["packet_digest"] != packet_digest:
                raise Refused("LF_CHECKPOINT_STALE")
            if intent["consumed"]:
                return before
        else:
            cp = self.checkpoint()
            if any(body.get(key) != value for key, value in cp.items()):
                raise Refused("LF_CHECKPOINT_STALE")
            if (body.keys() != cp.keys() | {"response_id", "resolution", "payload", "expires_at"} or
                    body["resolution"] != "APPROVE" or body["response_id"] != "fixture-response"):
                raise Refused("LF_SCHEMA_INVALID")
            validate_response_value(body["payload"])
            self.verify_signature(packet)
            intent = {"packet_digest": packet_digest, "payload": body["payload"],
                      "receipt": f"lf003-{packet_digest}", "consumed": False}
            self.record["intent"] = intent
            self.save()
            self.kill("response_intent")
        first, second = self.record["links"]
        result = self.complete_leaf(second["child"], intent)
        result = self.commit_parent(second, "middle", result)
        self.commit_parent(first, "root", result)
        intent["consumed"] = True
        self.save()
        return self.projection()

    def native_entry(self, _operation, instance):
        self.load_state()
        managed = [ROOT, *(link["child"] for link in self.record["links"])]
        locator = state.PassportManager(instance).resolved_path
        if any(locator == state.PassportManager(key).resolved_path for key in managed):
            raise Refused("LF_PERMISSION_DENIED")
        raise Refused("LF_STATE_CORRUPT")

    def probe_rearm(self):
        self.load_state()
        pm = self.manager(ROOT)
        with pm.lock():
            passport = self.load_passport(pm, ROOT, "root")
            runner = self.runner(ROOT, "root")
            before = payload.passport_to_json(passport)
            changed = self._rearm_failed_stages(runner, runner.compile(), passport)
            assert not changed and payload.passport_to_json(passport) == before
            assert stage_status(passport, "call") == STAMP.PAUSED
            print("native _rearm_failed_stages left the suspended call untouched", flush=True)
        return self.projection()


def check_structure(work, invalid):
    stage_orders = []
    with tempfile.TemporaryDirectory(dir=work) as temporary:
        for role in ROLES:
            definition = manifest(role)
            if role == "leaf":
                contract = definition["stages"][0]["operator_action"]["json_schema"]
                if invalid:
                    contract = {**contract, "$ref": "https://invalid.example/contract"}
                validate_fixture_schema(contract)
            path = Path(temporary) / f"{role}.json"
            atomic_json(path, definition)
            stage_orders.append(engine.LightflowEngine(engine.load_lightflow(str(path))).compile())
    return 0, {"state": "CHECKED", "stage_orders": stage_orders}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    operations = parser.add_subparsers(dest="operation", required=True)
    for name in ["start", "status", "resume", "check", "hold-lock", "native-entry", "probe-rearm"]:
        operations.add_parser(name)
    for name in ["start", "resume"]:
        operations.choices[name].add_argument("--kill-at")
    operations.choices["resume"].add_argument("response", type=Path)
    operations.choices["resume"].add_argument("--fixture-approval", action="store_true")
    operations.choices["check"].add_argument("--invalid", action="store_true")
    operations.choices["hold-lock"].add_argument("instance")
    operations.choices["native-entry"].add_argument("entry", choices=["resume", "start", "cleanup", "status"])
    operations.choices["native-entry"].add_argument("instance")
    args = parser.parse_args()
    work = args.work.resolve(strict=True)
    if not work.name.startswith("lf003-") or work.parent != Path("/tmp").resolve():
        parser.error("--work must be an existing lf003-* fixture directory directly beneath /tmp")
    os.environ.update(LF003_WORK=str(work), LIGHTFLOW_STATE_DIR=str(work / "native"),
                      LIGHTFLOW_NOTIFY="off", LF003_KILL=getattr(args, "kill_at", None) or "")
    probe = Experiment(work, getattr(args, "kill_at", None))
    try:
        if args.operation == "check":
            code, view = check_structure(work, args.invalid)
        elif args.operation == "hold-lock" and args.instance != "root":
            if (len(args.instance) != 26 or not args.instance.startswith("lf003-") or
                    any(char not in "0123456789abcdef" for char in args.instance[6:])):
                parser.error("hold-lock requires a synthetic child ID")
            with state.PassportManager(args.instance).lock():
                print("lock-ready", flush=True)
                input()
            return 0
        else:
            with probe.root_lock():
                if args.operation == "start":
                    code, view = probe.start_fixture()
                elif args.operation == "resume":
                    code, view = probe.resume_fixture(args.response, args.fixture_approval)
                elif args.operation == "native-entry":
                    code, view = probe.native_entry(args.entry, args.instance)
                elif args.operation == "probe-rearm":
                    code, view = probe.probe_rearm()
                elif args.operation == "hold-lock":
                    print("lock-ready", flush=True)
                    input()
                    return 0
                else:
                    probe.load_state()
                    if len(probe.record["links"]) < 2 or probe.record["links"][-1]["phase"] == "PREPARED":
                        code, view = 2, {"state": "PREPARED", "root_id": ROOT}
                    else:
                        code, view = probe.projection()
    except (BlockingIOError, state.LightflowRunningError):
        code, view = 4, {"state": "RUNNING", "code": "LF_STATE_CONFLICT"}
    except Refused as err:
        code = 1
        view = {"state": "NEEDS_RECONCILIATION" if err.reconcile else "REFUSED", "code": err.code}
    except (state.StateCorruptedError, KeyError, IndexError, TypeError):
        code, view = 1, {"state": "NEEDS_RECONCILIATION", "code": "LF_STATE_CORRUPT"}
    print(json.dumps(view, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
