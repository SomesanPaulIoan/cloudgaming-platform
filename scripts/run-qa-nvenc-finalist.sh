#!/usr/bin/env bash
# Compare a single Rust input-path change against the Phase 7 reference.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
[[ $# == 1 && -d $1 ]]
output=$(realpath "$1")
matrix=runtime/qa-rig4-matrix-enabled
rust=runtime/qa-rig4-rust-selkies
variant=runtime/qa-rig4-nvenc-variant
timing=runtime/qa-rig4-nvenc-timing
[[ ! -e $rust && ! -e $variant && ! -e $timing ]]
(set -o noclobber; : > "$matrix")
trap 'for marker in "$variant" "$rust" "$matrix"; do if [[ -f $marker ]]; then unlink "$marker"; fi; done' EXIT
(set -o noclobber; : > "$rust"; printf '%s\n' copy-input > "$variant")
export PYTHONPATH=.
for repeat in 1 2 3; do
    for scene in video kart; do
        log="$output/$repeat-$scene.log"
        (set -o noclobber; : > "$log")
        browser_ok=0
        if .venv/bin/python scripts/run-qa-gaming-benchmark.py --scene "$scene" --profile 50ms-15 \
                --hardware 8x16 --trace --engine-resources 2>&1 | tee "$log"; then
            browser_ok=1
        fi
        directory=$(sed -n 's/^Output directory: //p' "$log")
        if [[ -n $directory && -f $directory/50ms-15.json ]]; then
            .venv/bin/python scripts/qa-gaming-results.py "$directory" > "$output/$repeat-$scene.json"
        fi
        rg -q 'QA cleanup COMPLETED' "$log"
        [[ -s $output/$repeat-$scene.json && $browser_ok == 1 ]]
        if [[ $repeat == 1 ]]; then
            # If the first long pair already regresses, a slower trial isn't a finalist.
            .venv/bin/python - "$output/$repeat-$scene.json" "$scene" <<'PY'
import json
import sys

with open(sys.argv[1]) as source:
    data = json.load(source)["50ms-15"]
assert data["qa"]["nvencVariant"] == "copy-input" and data["seconds"] >= 600
maximum_freeze_ms = 1853 if sys.argv[2] == "video" else 947  # Phase 7 Rust reference
if data["freezeMs"] > maximum_freeze_ms:
    raise SystemExit("The copy variant regressed in the first long run")
PY
        fi
    done
done
