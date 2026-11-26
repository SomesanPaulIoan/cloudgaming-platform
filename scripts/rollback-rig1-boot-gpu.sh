#!/bin/bash
# Local recovery after the approved trial has exited. Default mode is read-only.
set -euo pipefail
[[ $(hostname -s) == paul-ioan-somesan-rig-ai-1 && $# -le 1 ]]
action=${1:---check}
[[ $action == --check || $action == --recover-approved-trial ]]
gpu=GPU-e2a3a153-00dc-ac83-badb-ce72f77e37bd
pci=/sys/bus/pci/devices/0000:65:00
group=$(readlink -f "$pci.0/iommu_group")
[[ ${group##*/} == 5 && $(readlink -f "$pci.1/iommu_group") == "$group" ]]
[[ $(ls "$group/devices" | paste -sd ' ' -) == '0000:65:00.0 0000:65:00.1' ]]
[[ $(cat "$pci.0/vendor" "$pci.0/device" "$pci.1/vendor" "$pci.1/device" | paste -sd ' ' -) == '0x10de 0x2702 0x10de 0x22bb' ]]
driver() {
    if [[ -L $1/driver ]]; then basename "$(readlink -f "$1/driver")"; else echo unbound; fi
}
printf 'GPU=%s audio=%s FLR=%s\n' "$(driver "$pci.0")" "$(driver "$pci.1")" "$(cat "$pci.0/reset_method")"
if [[ $action == --check ]]; then exit 0; fi

[[ $EUID == 0 ]]
exec 9>/run/lock/pcg-remote-pci-check.lock
flock -n 9
# Refuse intervention while any QEMU process may still hold the device.
if pgrep -f '(^|/)(qemu-system-[^ ]+|qemu-kvm)( |$)' >/dev/null; then
    echo 'QEMU is still running. Stop the diagnostic VM before rollback.' >&2
    exit 1
fi
if [[ -c /dev/vfio/5 ]] && fuser -s /dev/vfio/5; then
    echo 'VFIO group still in use. Rollback deferred.' >&2
    exit 1
fi
[[ $(docker inspect -f '{{index (index .HostConfig.DeviceRequests 0).DeviceIDs 0}}' pearl-gpu-65) == "$gpu" ]]
expected=(nvidia snd_hda_intel)
for fn in 0 1; do
    current=$(driver "$pci.$fn")
    [[ $current == "${expected[$fn]}" || $current == vfio-pci || $current == unbound ]]
    override=$(cat "$pci.$fn/driver_override")
    [[ $override == '(null)' || $override == vfio-pci || $override == "${expected[$fn]}" ]]
    [[ -w /sys/bus/pci/drivers/${expected[$fn]}/bind ]]
done
for fn in 0 1; do
    dev="$pci.$fn"
    current=$(driver "$dev")
    if [[ $current == vfio-pci ]]; then
        printf '%s\n' "${dev##*/}" >"$dev/driver/unbind"
    fi
    if [[ $current != "${expected[$fn]}" ]]; then
        printf '%s\n' "${expected[$fn]}" >"$dev/driver_override"
        printf '%s\n' "${dev##*/}" >"/sys/bus/pci/drivers/${expected[$fn]}/bind"
    fi
    printf '\n' >"$dev/driver_override"
    [[ $(driver "$dev") == "${expected[$fn]}" ]]
done
[[ $(nvidia-smi -i "$gpu" --query-gpu=uuid --format=csv,noheader) == "$gpu" ]]
[[ " $(cat "$pci.0/reset_method") " == *' flr '* ]]
if [[ $(nvidia-smi -i "$gpu" --query-gpu=persistence_mode --format=csv,noheader) != Enabled ]]; then
    nvidia-smi -i "$gpu" -pm 1
fi
if [[ $(docker inspect -f '{{.State.Running}}' pearl-gpu-65) != true ]]; then
    docker start pearl-gpu-65
fi
docker inspect -f '{{.State.Running}} {{.State.StartedAt}}' pearl-gpu-65
printf 'Rollback restored both host drivers. Verify a fresh accepted Pearl share for this StartedAt.\n'
