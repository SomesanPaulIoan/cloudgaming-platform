#!/bin/bash
# Three independent boots and browser peers per condition. External Chrome is pre-authorized.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
mode=${1:?pass closed, minimal, adaptive, or fullscreen}
case "$mode" in closed|minimal|adaptive|fullscreen) ;; *) exit 2;; esac
: "${PCG_QA_CDP:?external Chrome CDP is required}"
export PYTHONPATH=.
output=${2:?provide an empty private results directory}
mkdir -m 700 -- "$output"
marker=runtime/qa-rig2-network-enabled
owns_marker=0
cleanup() {
  if ((owns_marker)); then unlink "$marker"; fi
}
trap cleanup EXIT
for trial in 1 2 3; do
  for condition in natural realistic; do
    profile=()
    if [[ $condition == realistic ]]; then
      (set -o noclobber; : > "$marker")
      owns_marker=1
      profile=(--network add17 --ordered-jitter)
    fi
    log="$output/$condition-$trial.log"
    curl -fsS -o /dev/null "$PCG_QA_CDP/json/version"
    PCG_QA_PACING_MODES="$mode" PCG_QA_CLIENT_CLOCKS=1 PCG_QA_CLIENT_TAIL=$owns_marker \
      .venv/bin/python scripts/run-qa-gaming-benchmark.py --rig rig2 --scene kart --profile auto-15 \
      --trace "${profile[@]}" 2>&1 | tee "$log"
    captures=$(sed -n 's/^Output directory: //p' "$log")
    .venv/bin/python scripts/qa-gaming-results.py "$captures" > "$output/$condition-$trial.json"
    video_ssrc=$(jq -er '.[].qa.ice.videoSsrc' "$output/$condition-$trial.json")
    .venv/bin/python scripts/qa-client-pause-analysis.py "$captures/client-clock-anchor.txt" \
      "$captures/client-clock-0.csv" "$captures/client-clock-12.csv" \
      "$captures/auto-15-rtp-edge.jsonl" "$captures/auto-15-rtp-browser.jsonl" "$video_ssrc" \
      > "$output/$condition-$trial-client-pauses.json"
    cleanup
    owns_marker=0
  done
done
