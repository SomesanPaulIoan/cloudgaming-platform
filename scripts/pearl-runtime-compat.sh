#!/bin/bash
# Keep Docker's configured runtime path usable without starting any Vast service.
set -euo pipefail
[[ $EUID == 0 && $# == 0 && $(hostname -s) =~ ^pilot-ioan-somesan-rig-ai-[34]$ ]]
vendor=/usr/bin/nvidia-container-runtime
legacy=/var/lib/vastai_kaalia/latest/kaalia_docker_shim
actual=$(docker info --format '{{json .Runtimes}}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["nvidia"]["path"])')
[[ $actual == "$legacy" && -x $vendor ]]
[[ $(stat -Lc %u "$vendor") == 0 ]]
for unit in vastai vast_metrics vastai_bouncer; do
    [[ $(systemctl show -p LoadState --value "$unit") == not-found ]]
done
for dir in /var/lib/vastai_kaalia /var/lib/vastai_kaalia/latest; do
    [[ ! -L $dir ]]
    if [[ ! -d $dir ]]; then install -d -m 0755 -o root -g root "$dir"; fi
    [[ $(stat -c '%u:%a' "$dir") == 0:755 ]]
done
if [[ ! -e $legacy && ! -L $legacy ]]; then ln -s "$vendor" "$legacy"; fi
[[ $(readlink "$legacy") == "$vendor" ]]
gpu=$(docker inspect -f '{{index (index .HostConfig.DeviceRequests 0).DeviceIDs 0}}' pearl-gpu-c1)
if [[ $(docker inspect -f '{{.State.Running}}' pearl-gpu-c1) == false ]]; then
    [[ $gpu =~ ^GPU-[0-9a-f-]{36}$ ]]
    [[ $(basename "$(readlink -f /sys/bus/pci/devices/0000:c1:00.0/driver)") == nvidia ]]
    [[ $(nvidia-smi -i "$gpu" --query-gpu=uuid --format=csv,noheader) == "$gpu" ]]
    docker start pearl-gpu-c1
fi
docker inspect -f '{{.Name}} {{.State.Running}} {{.State.StartedAt}}' pearl-gpu-c1
