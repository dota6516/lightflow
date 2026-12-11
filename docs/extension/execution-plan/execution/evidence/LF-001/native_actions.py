"""Pure local actions for the LF-001 native CLI smoke test."""


def prepare(payload: dict, *, dry_run: bool = False) -> dict:
    return {"prepared_number": payload["number"] + 1}


def finish(payload: dict, *, dry_run: bool = False) -> dict:
    return {"answer": payload["outputs"]["prepare"]["prepared_number"] * 2}
