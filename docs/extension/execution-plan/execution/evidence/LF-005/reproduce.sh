#!/bin/sh
# Use only local packages, temporary state and synthetic definitions.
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
lf_work=$(mktemp -d "${TMPDIR:-/tmp}/lf005-tests.XXXXXXXX")
trap 'rm -rf -- "$lf_work"' EXIT
mkdir "$lf_output" "$lf_work/build-source" "$lf_work/wheel" "$lf_work/installed" \
    "$lf_work/state" "$lf_work/external"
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
    printf 'fork_head=%s\nupstream=%s\n' "$(git rev-parse HEAD)" "$(git rev-parse upstream/main)"
    "$lf_python" -Bc 'from lightflow.extensions.storage import definition_store; print("source=" + definition_store.__file__)'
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

lf_result=0
run_logged "$lf_output/snapshots.log" "$lf_python" -B -m unittest discover -s tests \
    -p test_definition_snapshots.py -v || lf_result=1
run_logged "$lf_output/full-regression.log" "$lf_python" -B -m unittest discover -s tests -v \
    || lf_result=1
run_logged "$lf_output/stdlib-regression.log" "$lf_python" -BS -m unittest discover -s tests -v \
    || lf_result=1

wheel_check() (
    set -e
    cd "$lf_work"
    unset PYTHONPATH
    "$lf_python" -m pip wheel --no-index --no-build-isolation --no-deps --disable-pip-version-check \
        --wheel-dir "$lf_work/wheel" "$lf_work/build-source"
    "$lf_python" -m pip install --no-index --no-deps --disable-pip-version-check \
        --target "$lf_work/installed" "$lf_work"/wheel/*.whl
    PYTHONPATH="$lf_work/installed" "$lf_python" -B "$lf_evidence/capture_snapshot.py" \
        "$lf_work/installed" "$lf_work" "$lf_output"
)
cp -R lightflow pyproject.toml README.md LICENSE "$lf_work/build-source/"
run_logged "$lf_output/wheel-snapshot.log" wheel_check || lf_result=1
exit "$lf_result"
