#!/usr/bin/env bash
# Native isolated encoder probe on Rig 4, with an out-of-process Pearl restore timer.
set -Eeuo pipefail
umask 077
[[ $EUID == 0 && $(hostname -s) == paul-ioan-somesan-rig-ai-4 && $# == 3 ]]
work=$1
scope=$2
codec=$3
[[ $work =~ ^/var/tmp/pcg-phase9\.[a-zA-Z0-9]{8}$ && -x $work/nvenc-isolation ]]
[[ $scope == target || $scope == all ]]
[[ $codec == h264 || $codec == hevc || $codec == av1 ]]

exec 9>>/run/lock/pcg-remote-pci-check.lock
flock -sn 9
groups=(30)
miners=(pearl-gpu-41)
if [[ $scope == all ]]; then
    groups=(0 15 30 32 47)
    miners=(pearl-gpu-01 pearl-gpu-41 pearl-gpu-42 pearl-gpu-81 pearl-gpu-c1)
fi
for group in "${groups[@]}"; do
    exec {descriptor}>>"/run/lock/pcg-staging-vfio-$group.lock"
    flock -xn "$descriptor"
done
for service in vastai vast_metrics; do
    ! systemctl is-active --quiet "$service"
done
! pgrep -x qemu-system-x86 >/dev/null
[[ $(docker ps --format '{{.Names}}' | sort | tr '\n' ' ') == 'pearl-gpu-01 pearl-gpu-41 pearl-gpu-42 pearl-gpu-81 pearl-gpu-c1 ' ]]
for miner in "${miners[@]}"; do
    [[ $(docker inspect -f '{{.State.Running}}' "$miner") == true ]]
done
if ! read -rt 15 authorization || [[ $authorization != RUN ]]; then
    exit 1
fi

unit="pcg-qa-pearl-restore-${work##*.}-$scope"
systemd-run --quiet --unit="$unit" --on-active=4m /usr/bin/docker start "${miners[@]}"
systemctl is-active --quiet "$unit.timer"
restore() {
    if docker start "${miners[@]}" >&2; then
        for miner in "${miners[@]}"; do
            [[ $(docker inspect -f '{{.State.Running}}' "$miner") == true ]] || return 1
        done
        systemctl stop "$unit.timer"
    fi
}
trap restore EXIT
trap 'exit 130' HUP INT TERM
docker stop -t 3 "${miners[@]}" >&2
for miner in "${miners[@]}"; do
    [[ $(docker inspect -f '{{.State.Running}}' "$miner") == false ]]
done
printf 'PAUSED\n'
sample() {
    date -u +%FT%TZ
    nvidia-smi --query-gpu=pci.bus_id,name,driver_version,pstate,temperature.gpu,power.draw,clocks.gr,clocks.mem,utilization.gpu,utilization.memory,pcie.link.gen.current,pcie.link.width.current --format=csv,noheader
    cat /proc/pressure/{cpu,memory,io}
    docker ps --format '{{.Names}}'
}
(
    while true; do sample; sleep 10; done
) > "$work/$scope-$codec-environment.txt" &
sampler=$!
trap 'kill "$sampler" 2>/dev/null || true; restore' EXIT
runuser -u paul-ioan-somesan-rig-ai-4 -- env LD_LIBRARY_PATH="$work" timeout 150 \
    "$work/nvenc-isolation" 0000:41:00.0 120 "$codec"
