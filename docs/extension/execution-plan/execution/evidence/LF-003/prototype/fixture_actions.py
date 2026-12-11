"""Synthetic actions with observable imports, results, and a local effect."""

import os
from pathlib import Path
import signal

WORK = Path(os.environ["LF003_WORK"])
(WORK / "business-import.log").touch()


def call_sentinel(payload):
    raise AssertionError("the managed dispatch must intercept this stage")


def produce(payload):
    with (WORK / "effect.log").open("a", encoding="utf-8") as log:
        log.write("performed\n")
        log.flush()
        os.fsync(log.fileno())
    if os.environ.get("LF003_KILL") == "unknown_effect":
        print("inject SIGKILL after local effect and before completion", flush=True)
        os.kill(os.getpid(), signal.SIGKILL)
    return {"value": payload["outputs"]["review"]["note"]}


def downstream(payload):
    return {"value": payload["outputs"]["call"]["result"]["value"]}
