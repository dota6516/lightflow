#!/bin/sh
# Run only against temporary archives, temporary Passports and synthetic signing keys.
set -eu

if [ "$#" -ne 2 ] || [ ! -x "$1" ]; then
    echo "Usage: sh reproduce.sh /absolute/path/to/python3.12 /absolute/path/to/new-output-dir" >&2
    exit 1
fi
case "$1:$2" in
    /*:/*) ;;
    *) echo "Use absolute paths for the interpreter and output directory." >&2
       exit 1 ;;
esac

lf_python=$1
lf_output=$2
lf_evidence=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
lf_repo=$(git -C "$lf_evidence" rev-parse --show-toplevel)
lf_upstream=53a757ac1bf677782c9392d403d1e7fffc07e8a8
lf_legacy=2940cc4b4ad702d20b16c1a76a5716b223a9bf98
lf_work=$(mktemp -d /tmp/lf-m0-lf003-repro.XXXXXXXX)
trap 'rm -rf -- "$lf_work"' EXIT
mkdir "$lf_output" "$lf_work/source" "$lf_work/legacy" "$lf_work/state" "$lf_work/external"
mkdir "$lf_output/native-cli-passports"
git -C "$lf_repo" archive "$lf_upstream" > "$lf_work/source.tar"
tar -xf "$lf_work/source.tar" -C "$lf_work/source"
git -C "$lf_repo" archive "$lf_legacy" > "$lf_work/legacy.tar"
tar -xf "$lf_work/legacy.tar" -C "$lf_work/legacy"

export PYTHONPATH="$lf_work/source"
export LIGHTFLOW_STATE_DIR="$lf_work/state"
export TEST_TMPDIR="$lf_work/external"
export LIGHTFLOW_NOTIFY=off
export LIGHTFLOW_OPERATOR=lf003-fixture
unset LIGHTFLOW_ALLOWED_IMPORT_PREFIXES
unset LF003_TEST_ENV_CHANGE
cd "$lf_work/source"

{
    date '+%Y-%m-%dT%H:%M:%S%z'
    uname -srm
    if command -v sw_vers >/dev/null; then sw_vers; fi
    if [ "$(uname -s)" = Darwin ]; then mount | awk '$3 == "/System/Volumes/Data"'; fi
    "$lf_python" --version
    "$lf_python" -m pip list --format=freeze
    ssh -V
    printf 'upstream=%s\nlegacy_producer=%s\n' "$lf_upstream" "$lf_legacy"
    "$lf_python" -B -c 'from lightflow import engine; print("source=" + engine.__file__)'
    printf 'source_archive '
    shasum -a 256 "$lf_work/source.tar"
    printf 'fixture_lock '
    shasum -a 256 "$lf_evidence/../LF-001/requirements-python312.txt"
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

export LF003_CAPTURE_DIR="$lf_output/snapshots"
lf_failure=0
run_logged "$lf_output/prototype.log" /usr/bin/time -p "$lf_python" -B "$lf_evidence/prototype/test_probe.py" || lf_failure=1
run_logged "$lf_output/native-contracts.log" "$lf_python" -B "$lf_evidence/../LF-002/check_native_contracts.py" || lf_failure=1
run_logged "$lf_output/native-cli.log" "$lf_python" -B "$lf_evidence/../LF-001/check_native_cli.py" \
    "$lf_work/legacy" "$lf_work/source" "$lf_output/native-cli-passports" || lf_failure=1
run_logged "$lf_output/upstream-unittest.log" "$lf_python" -B -m unittest discover -s tests -v || lf_failure=1
exit "$lf_failure"
