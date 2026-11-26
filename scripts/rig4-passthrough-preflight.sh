#!/bin/bash
# Read-only verification of selected authorized GPU workloads.
set -euo pipefail
[[ $EUID == 0 && $(hostname -s) == paul-ioan-somesan-rig-ai-4 ]]
if pgrep -x qemu-system-x86 >/dev/null; then
    echo 'Rig 4 has a running QEMU process. Stop the pilot preflight here.' >&2
    exit 1
fi
for unit in vastai vast_metrics; do
    if systemctl is-active --quiet "$unit"; then
        echo "Active workload service: $unit" >&2
        exit 1
    fi
done
declare -A uuid=(
    [41]=GPU-56ecb253-e236-149b-015c-315783c66531
    [81]=GPU-bb8fe53c-aa4c-5a3d-ffa6-0377b25d678c
    [01]=GPU-771d085f-6921-12e9-2f44-df31e78fdec8
    [42]=GPU-14adb696-1c6e-c7a8-e4f1-306bfb82118a
    [c1]=GPU-665ab39b-4d12-ebd5-ebe4-08920b21dbc7
)
if (( $# == 0 )); then set -- 41 81; fi
for slot in "$@"; do
    [[ $slot =~ ^(01|41|42|81|c1)$ ]]
    pci="0000:$slot:00"
    expected=${uuid[$slot]}
    miner="pearl-gpu-$slot"
    id=$(docker inspect --format '{{.Id}}' "$miner")
    [[ $(docker inspect --format '{{.State.Running}}' "$miner") == true ]]
    [[ $(nvidia-smi -i "$expected" --query-gpu=pci.bus_id --format=csv,noheader) == "00000000:${slot^^}:00.0" ]]
    path="/sys/bus/pci/devices/$pci"
    [[ $(basename "$(readlink -f "$path.0/driver")") == nvidia ]]
    [[ $(basename "$(readlink -f "$path.1/driver")") == snd_hda_intel ]]
    [[ $(readlink -f "$path.0/iommu_group") == "$(readlink -f "$path.1/iommu_group")" ]]
    [[ $(<"$path.0/reset_method") == flr ]]
    holders=$(nvidia-smi -i "$expected" --query-compute-apps=pid --format=csv,noheader)
    [[ -n $holders ]]
    while IFS= read -r pid; do
        [[ $pid =~ ^[1-9][0-9]*$ ]]
        grep -Fq -- "$id" "/proc/$pid/cgroup" || {
            echo "PID $pid does not belong to $miner" >&2
            exit 1
        }
    done <<<"$holders"
    printf '%s %s: compute holders belong to %s; IOMMU group %s; FLR\n' \
        "$pci.0" "$expected" "$miner" "$(basename "$(readlink -f "$path.0/iommu_group")")"
    docker inspect --format '{{json .HostConfig.DeviceRequests}}' "$miner" |
        python3 -c 'import json, sys; r = json.load(sys.stdin); sys.exit(not (len(r) == 1 and r[0]["DeviceIDs"] == [sys.argv[1]] and r[0]["Count"] == 0))' "$expected"
done
