"""Test macOS worker isolation with synthetic signing material in /tmp."""

from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory

SANDBOX = "/usr/bin/sandbox-exec"
SSH = "/usr/bin/ssh-keygen"
NAMESPACE = "lightflow-lf003"
WORKER = """
from pathlib import Path
import sys

signer, trust, state, mailbox = (Path(p) for p in sys.argv[1:])
for path in (signer, trust, state):
    for mode in ("rb", "ab"):
        try:
            with path.open(mode):
                pass
        except PermissionError:
            print(f"denied {mode} {path.name}")
        else:
            raise SystemExit(f"unexpected access: {mode} {path.name}")
assert mailbox.read_text() == "fixture review"
mailbox.with_suffix(".response").write_text("fixture worker result")
"""


def run(command, *, statement=None):
    print("$ " + shlex.join([str(part) for part in command]), flush=True)
    result = subprocess.run(command, input=statement, capture_output=True, text=True,
                            check=False, timeout=10)
    print(result.stdout + result.stderr, end="", flush=True)
    print(f"exit_code={result.returncode}", flush=True)
    return result.returncode


def check():
    if not Path(SANDBOX).exists():
        print("NOT_RUN: macOS sandbox-exec is unavailable", flush=True)
        return 2
    if run([SANDBOX, "-p", "(version 1) (allow default)", "/usr/bin/true"]):
        print("NOT_RUN: execution environment cannot apply a nested Seatbelt profile", flush=True)
        return 2
    with TemporaryDirectory(prefix="lf003-isolation-", dir="/tmp") as directory:
        work = Path(directory).resolve()
        fixtures = work / "restricted"
        fixtures.mkdir(mode=0o700)
        key = fixtures / "fixture-key"
        trust = fixtures / "fixture-trust"
        state = fixtures / "fixture-state"
        mailbox = work / "mailbox"
        mailbox.write_text("fixture review")
        state.write_text("fixture state")
        if run([SSH, "-q", "-t", "ed25519", "-N", "", "-f", key]):
            return 1
        trust.write_text("lf003-reviewer " + key.with_suffix(".pub").read_text())
        profile = f"""(version 1)
(allow default)
(deny file-read* file-write* (subpath "{fixtures}"))
(deny network*)
"""
        if run([SANDBOX, "-p", profile, sys.executable, "-B", "-c", WORKER,
                key, trust, state, mailbox]):
            return 1
        assert mailbox.with_suffix(".response").read_text() == "fixture worker result"
        statement = work / "decision"
        statement.write_text("LF-003 synthetic decision")
        if run([SSH, "-Y", "sign", "-f", key, "-n", NAMESPACE, statement]):
            return 1
        if run([SSH, "-Y", "verify", "-f", trust, "-I", "lf003-reviewer",
                "-n", NAMESPACE, "-s", statement.with_suffix(".sig")],
               statement=statement.read_text()):
            return 1
        print("PASS: confined worker denied access, external signer and verifier succeeded", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(check())
