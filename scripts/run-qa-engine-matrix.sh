#!/usr/bin/env bash
# Independent sessions in rotating order to limit time-of-day bias.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
[[ ( $# == 1 || ( $# == 2 && $2 == --resume ) ) && -d $1 ]]
output=$(realpath "$1")
resume=${2:-}
matrix=runtime/qa-rig4-matrix-enabled
rust=runtime/qa-rig4-rust-selkies
bridge=runtime/qa-rig4-bridge-preserve
pacer=runtime/qa-rig4-pacer-accrue
for marker in "$rust" "$bridge" "$pacer"; do [[ ! -e $marker ]]; done
(set -o noclobber; : > "$matrix")
cleanup() {
    for marker in "$rust" "$bridge"; do
        if [[ -f $marker ]]; then unlink "$marker"; fi
    done
    unlink "$matrix"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
export PYTHONPATH=.
variants=(original bridge rust bridge rust original rust original bridge)
for index in "${!variants[@]}"; do
    variant=${variants[index]}
    logfile="$output/$((index + 1))-$variant.log"
    if [[ $resume == --resume && -e $logfile ]]; then
        if rg -q 'QA cleanup COMPLETED' "$logfile" &&
           rg -q 'stream authenticated and measured' "$logfile"; then
            continue
        fi
        backup=$(mktemp "$output/$((index + 1))-$variant.incomplete.XXXXXXXX")
        mv -- "$logfile" "$backup"
    fi
    case $variant in
        bridge) (set -o noclobber; : > "$bridge") ;;
        rust) (set -o noclobber; : > "$rust") ;;
    esac
    (set -o noclobber; : > "$logfile")
    .venv/bin/python scripts/run-qa-gaming-benchmark.py --scene video --profile 50ms-15 \
      --hardware 8x16 --trace --engine-resources 2>&1 | tee "$logfile"
    rg -q 'QA cleanup COMPLETED' "$logfile"
    for marker in "$rust" "$bridge"; do
        if [[ -f $marker ]]; then unlink "$marker"; fi
    done
done
