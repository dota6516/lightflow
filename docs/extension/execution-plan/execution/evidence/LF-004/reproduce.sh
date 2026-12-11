#!/bin/sh
# Exercise the LF-004 worktree, using temporary runtime state and archives.
set -eu

if [ "$#" -ne 2 ] || [ ! -x "$1" ]; then
    echo "Usage: sh reproduce.sh /absolute/path/to/python3.12 /absolute/path/to/new-output-dir" >&2
    exit 1
fi
case "$1:$2" in
    /*:/*) ;;
    *) echo "Use absolute paths for the interpreter and output directory." >&2; exit 1 ;;
esac
lf_python=$1
lf_output=$2
lf_evidence=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
lf_repo=$(git -C "$lf_evidence" rev-parse --show-toplevel)
lf_base=53a757ac1bf677782c9392d403d1e7fffc07e8a8
lf_legacy=2940cc4b4ad702d20b16c1a76a5716b223a9bf98
lf_work=$(mktemp -d "${TMPDIR:-/tmp}/lf004-tests.XXXXXXXX")
trap 'rm -rf -- "$lf_work"' EXIT
mkdir "$lf_output" "$lf_work/legacy" "$lf_work/state" "$lf_work/external" \
    "$lf_work/build-source" "$lf_work/wheel" "$lf_work/installed"
mkdir "$lf_output/native-cli-passports"
git -C "$lf_repo" archive "$lf_legacy" > "$lf_work/legacy.tar"
tar -xf "$lf_work/legacy.tar" -C "$lf_work/legacy"
export PYTHONPATH="$lf_repo" PYTHONDONTWRITEBYTECODE=1 TZ=Asia/Shanghai
export LIGHTFLOW_STATE_DIR="$lf_work/state" TEST_TMPDIR="$lf_work/external"
export LIGHTFLOW_NOTIFY=off
unset LIGHTFLOW_ALLOWED_IMPORT_PREFIXES
cd "$lf_repo"

{
    date '+%Y-%m-%dT%H:%M:%S%z'
    uname -srm
    if command -v sw_vers >/dev/null; then sw_vers; fi
    "$lf_python" --version
    "$lf_python" -m pip list --format=freeze
    printf 'locked_upstream=%s\nlegacy_producer=%s\nfork_head=%s\n' \
        "$lf_base" "$lf_legacy" "$(git rev-parse HEAD)"
    "$lf_python" -Bc 'from lightflow.extensions import manifest; print("source=" + manifest.__file__)'
    git status --short --untracked-files=normal
} > "$lf_output/environment.log" 2>&1

run_logged() {
    lf_log=$1
    shift
    printf 'command:' > "$lf_log"
    printf ' [%s]' "$@" >> "$lf_log"
    printf '\n' >> "$lf_log"
    lf_status=0
    "$@" >> "$lf_log" 2>&1 || lf_status=$?
    printf '\nprocess_exit_code=%s\n' "$lf_status" >> "$lf_log"
    return "$lf_status"
}

lf_failure=0
run_logged "$lf_output/contracts.log" "$lf_python" -B -m unittest discover -s tests \
    -p test_extension_contracts.py -v || lf_failure=1
run_logged "$lf_output/full-regression.log" "$lf_python" -B -m unittest discover -s tests -v \
    || lf_failure=1
run_logged "$lf_output/stdlib-regression.log" "$lf_python" -BS -m unittest discover -s tests -v \
    || lf_failure=1
run_logged "$lf_output/native-contracts.log" "$lf_python" -B \
    "$lf_evidence/../LF-002/check_native_contracts.py" || lf_failure=1
run_logged "$lf_output/native-cli.log" "$lf_python" -B \
    "$lf_evidence/../LF-001/check_native_cli.py" "$lf_work/legacy" "$lf_repo" \
    "$lf_output/native-cli-passports" || lf_failure=1

cp -R lightflow pyproject.toml README.md LICENSE "$lf_work/build-source/"
wheel_check() (
    set -e
    cd "$lf_work"
    unset PYTHONPATH
    "$lf_python" -m pip wheel --no-index --no-build-isolation --no-deps --disable-pip-version-check \
        --wheel-dir "$lf_work/wheel" "$lf_work/build-source"
    "$lf_python" -m pip install --no-index --no-deps --disable-pip-version-check \
        --target "$lf_work/installed" "$lf_work"/wheel/*.whl
    PYTHONPATH="$lf_work/installed" "$lf_python" -B - "$lf_work/installed" \
        "$lf_repo/tests/extensions/fixtures/manifest-v1.yaml" <<'PY'
from pathlib import Path
import sys
from lightflow.extensions import manifest
from lightflow.extensions.contracts import plan
from lightflow.extensions.schemas import validate_schema

root = Path(sys.argv[1])
for module in (manifest, plan):
    module_path = Path(module.__file__)
    assert module_path.is_relative_to(root), module_path
    print(module_path)
definition = manifest.load_manifest(sys.argv[2])
assert definition.execution_order == ("prepare", "requirements", "review", "execute")
validate_schema(definition.input_schema)
print("PASS: installed wheel includes and loads extension contracts and schemas")
PY
)
run_logged "$lf_output/wheel.log" wheel_check || lf_failure=1
exit "$lf_failure"
