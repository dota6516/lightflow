"""Run native CLI smoke checks and capture original Passport bytes."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory


def run_checks(upstream_old: Path, upstream: Path, output: Path) -> None:
    fixtures = Path(__file__).resolve().parent
    manifest = f"--lightflow={fixtures / 'native-workflow.yaml'}"
    with TemporaryDirectory(prefix="lf001-native-cli-") as temporary:
        state = Path(temporary)
        env = os.environ.copy()
        env.update(
            LIGHTFLOW_STATE_DIR=str(state),
            LIGHTFLOW_OPERATOR="LF-001-fixture",
            PYTHONPATH=str(fixtures),
        )

        def cli(source: Path, expected: int, *args: str) -> str:
            command = [sys.executable, "-B", "-m", "lightflow", *args]
            print(f"[cwd={source}; LIGHTFLOW_STATE_DIR={state}] {shlex.join(command)}")
            result = subprocess.run(
                command, cwd=source, env=env, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, timeout=30, check=False,
            )
            print(result.stdout, end="")
            print(f"exit_code={result.returncode} expected={expected}\n")
            assert result.returncode == expected, args
            return result.stdout

        def check_run(start_source: Path, label: str) -> None:
            log_id = f"--log_id={label}"
            passport = state / f"lightflow_state_{label}" / "passport.json"
            cli(start_source, 2, "start", manifest, log_id, '--payload={"number":20}')
            paused_bytes = passport.read_bytes()
            paused = json.loads(paused_bytes)
            assert paused["passport_version"] == 1
            assert paused["stamps"][-1]["status"] == "PAUSED"
            assert paused["stamps"][-1]["stage_name"] == "review"
            assert paused["payload"]["outputs"]["prepare"] == {"prepared_number": 21}
            assert "finish" not in paused["payload"]["outputs"]
            (output / f"{label}-paused.passport.json").write_bytes(paused_bytes)

            assert "PAUSED" in cli(upstream, 2, "status", log_id)
            assert passport.read_bytes() == paused_bytes
            cli(
                upstream, 0, "resume", log_id, "--stage=review",
                "--resolution=APPROVE", '--payload={"note":"fixture"}',
            )
            assert "COMPLETED" in cli(upstream, 0, "status", log_id)
            completed_bytes = passport.read_bytes()
            completed = json.loads(completed_bytes)
            assert completed["passport_version"] == paused["passport_version"]
            assert completed["stamps"][:len(paused["stamps"])] == paused["stamps"]
            assert completed["payload"]["outputs"]["review"]["note"] == "fixture"
            assert completed["payload"]["outputs"]["finish"] == {"answer": 42}
            assert completed["stamps"][-1]["status"] == "COMPLETED"
            assert completed["stamps"][-1]["stage_name"] == "finish"
            (output / f"{label}-completed.passport.json").write_bytes(completed_bytes)
            print(f"{label} original paused SHA-256: {sha256(paused_bytes).hexdigest()}")
            print(f"{label} original completed SHA-256: {sha256(completed_bytes).hexdigest()}")

        cli(upstream, 3, "status", "--log_id=missing")
        cli(upstream, 0, "dry_run", manifest, '--payload={"number":20}')
        assert not list(state.glob("lightflow_state_*/passport.json"))
        check_run(upstream, "native-v075")
        check_run(upstream_old, "legacy-v074")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream_old", type=Path)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run_checks(args.upstream_old.resolve(), args.upstream.resolve(), args.output.resolve())
    print("PASS: native CLI and legacy Passport assertions")
