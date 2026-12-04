#!/bin/bash
# First passthrough cycle only. Expects a reviewed root-owned libvirt domain XML.
set -euo pipefail
[[ $EUID == 0 && $# == 1 ]]
live=0
if [[ $1 =~ ^/var/lib/libvirt/images/gaming-pilot/network\.[a-zA-Z0-9]{8}/domain\.xml$ ]]; then
    live=1
    id -u pcgaming-sbox >/dev/null
    [[ $(stat -c %u "$(dirname -- "$1")") == 0 ]]
    nft list table inet pcgaming_stream >/dev/null
else
    [[ $1 =~ ^/var/lib/libvirt/images/gaming-pilot/domain(-desktop)?\.xml$ ]]
fi
[[ $(hostname -s) == paul-ioan-somesan-rig-ai-2 ]]
[[ $(stat -c %u:%a "$1") == 0:600 ]]
slot=${PCG_GPU_SLOT:-c1}
[[ $slot =~ ^(01|81|82|c1|c2)$ ]]
if ((!live)); then [[ $slot == c1 ]]; fi
exec 9>"/run/lock/private-cloud-gaming-$slot.lock"
flock -n 9
export LC_ALL=C
command -v fuser >/dev/null
if [[ $slot == c1 && -z ${PCG_RIG2_HARDWARE:-} ]]; then
    gpu=GPU-06177836-e3bb-94f3-4a27-93c4de292fe6
    bridge=c0:01
else
    read -r gpu bridge < <(python3 - "$PCG_RIG2_HARDWARE" "$slot" <<'PYGPU'
import json,sys
with open(sys.argv[1]) as stream:
    device = json.load(stream)[sys.argv[2]]
print(device["uuid"],device["bridge"])
PYGPU
)
fi
[[ $gpu =~ ^GPU-[0-9a-f-]{36}$ && $bridge =~ ^[0-9a-f]{2}:[0-9a-f]{2}$ ]]
pci="/sys/bus/pci/devices/0000:$slot:00"
miner="pearl-gpu-$slot"
others=()
for sibling in 01 81 82 c1 c2; do
    if [[ $sibling != "$slot" ]]; then others+=("pearl-gpu-$sibling"); fi
done
v() { virsh --connect qemu:///system "$@"; }
for unit in vastai.service vast_metrics.service vastai_bouncer.service; do
    [[ $(systemctl show -p LoadState --value "$unit") == not-found ]]
done
host_owns_gpu() {
    [[ $(basename "$(readlink -f "$pci.0/driver")") == nvidia &&
       $(basename "$(readlink -f "$pci.1/driver")") == snd_hda_intel ]] &&
    nvidia-smi -i "$gpu" --query-gpu=uuid --format=csv,noheader | grep -Fxq "$gpu"
}
verify_other_miners() {
    local name
    for name in "${others[@]}"; do
        [[ $(docker inspect -f '{{.State.Running}}' "$name") == true ]] || return 1
        docker logs --since 45s --tail 250 "$name" 2>&1 |
            awk '/event=large\.progress .*proof_per_sec=/ { ok=1 } END { exit !ok }' || return 1
    done
}
domain=$(python3 - "$1" "$live" "$slot" <<'PY'
import os, pwd, re, sys
from xml.etree import ElementTree as E
root = E.parse(sys.argv[1]).getroot()
name = root.findtext("name")
if not re.fullmatch(r"gaming-[0-9a-f-]{36}", name):
    raise SystemExit("Unexpected domain name")
devices = root.findall("devices/hostdev")
addresses = [node.find("source/address").attrib for node in devices
             if node.get("managed") == "yes" and node.get("type") == "pci"]
expected = [dict(domain="0x0000", bus=f"0x{sys.argv[3]}", slot="0x00", function=f"0x{i}") for i in (0,1)]
if len(devices) != 2 or addresses != expected:
    raise SystemExit("Pilot must use the selected GPU and its audio function")
interfaces = root.findall("devices/interface")
if sys.argv[2] == "1":
    account = pwd.getpwnam("pcgaming-sbox")
    if os.environ.get("PCG_RIG2_WEBRTC") == "1":
        endpoints = [
            ("pcgice3", "52:54:00:72:30:01"),
            ("pcgsteam3", "52:54:00:72:30:02"),
        ]
        actual = []
        for interface in interfaces:
            target, mac = interface.find("target"), interface.find("mac")
            if (interface.get("type") != "ethernet" or interface.find("source") is not None
                    or target is None or target.get("managed") != "no" or mac is None):
                raise SystemExit("Streaming requires dedicated isolated TAP interfaces")
            actual.append((target.get("dev"), mac.get("address")))
        if actual != endpoints:
            raise SystemExit("Unexpected streaming TAP mapping")
    elif len(interfaces) != 1 or interfaces[0].get("type") != "user":
        raise SystemExit("Streaming pilot requires one user-mode NIC")
    if root.findtext("seclabel[@model='dac']/label") != f"+{account.pw_uid}:+{account.pw_gid}":
        raise SystemExit("Streaming pilot requires the isolated account")
elif interfaces:
    raise SystemExit("Offline pilot cannot use a NIC")
print(name)
PY
)
v domcapabilities >/dev/null
! v dominfo "$domain" >/dev/null 2>&1
host_owns_gpu
verify_other_miners
[[ $(docker inspect -f '{{.State.Running}} {{json .HostConfig.DeviceRequests}}' "$miner") ==    "true [{\"Driver\":\"\",\"Count\":0,\"DeviceIDs\":[\"$gpu\"],\"Capabilities\":[[\"gpu\"]],\"Options\":{}}]" ]]
minor=$(awk -F: '/^Device Minor:/ {gsub(/[[:space:]]/,"",$2); print $2}'     "/proc/driver/nvidia/gpus/0000:$slot:00.0/information")
[[ "$minor" =~ ^[0-9]+$ && -c /dev/nvidia$minor ]]
gpu_node=/dev/nvidia$minor
persistence=$(nvidia-smi -i "$gpu" --query-gpu=persistence_mode --format=csv,noheader)
[[ $persistence == Enabled || $persistence == Disabled ]]
reset_methods=$(cat "$pci.0/reset_method")
[[ " $reset_methods " == *" flr "* ]]
[[ $(cat "$pci.0/boot_vga") == 0 ]]
group=$(readlink -f "$pci.0/iommu_group")
[[ "$group" == "$(readlink -f "$pci.1/iommu_group")" ]]
expected_group=$(printf '%s\n' "0000:$bridge.0" "0000:$bridge.1" "0000:$slot:00.0" "0000:$slot:00.1" | sort | paste -sd ' ' -)
[[ $(ls "$group/devices" | sort | paste -sd ' ' -) == "$expected_group" ]]
[[ -z $(find /etc/libvirt/hooks -mindepth 1 -print) ]]
# Existing domains would require checking their PCI and resource ownership separately.
[[ -z $(v list --all --name) ]]
log=$(mktemp /var/tmp/private-cloud-gaming-pci.XXXXXXXX)
host_log=$(mktemp /var/tmp/private-cloud-gaming-pci-host.XXXXXXXX)
run_xml=$(mktemp /var/lib/libvirt/images/gaming-pilot/domain-run.XXXXXXXX)
python3 - "$1" "$log" <<'PYXML' >"$run_xml"
import sys
from xml.etree import ElementTree as ET
root = ET.parse(sys.argv[1]).getroot()
devices = root.find("devices")
console = devices.find("console")
devices.remove(console)
serial = ET.SubElement(devices, "serial", type="pty")
ET.SubElement(serial, "log", file=sys.argv[2], append="off")
ET.SubElement(serial, "target", type="isa-serial", port="0")
print(ET.tostring(root, encoding="unicode"))
PYXML
printf 'Guest console: %s\nHost diagnostics: %s\n' "$log" "$host_log"
persistence_changed=0
reset_changed=0
trial_start=$(date -u +%Y-%m-%dT%H:%M:%SZ)
snapshot_handles() {
    local node ids pid
    for node in "$@"; do
        [[ -c $node ]] || continue
        # fuser writes PID-only results to stdout and device names to stderr.
        ids=$(fuser "$node" 2>>"$host_log") || true
        printf '%s %s\n' "$node" "${ids:-clear}" >&2
        for pid in $ids; do
            ps -p "$pid" -o pid=,user=,comm= >&2 || true
            printf '%s\n' "$pid"
        done
    done
}
shopt -s nullglob
audio_nodes=()
for card in "$pci.1"/sound/card*; do
    ordinal=${card##*card}
    audio_nodes+=(/dev/snd/*C"$ordinal"*)
done
restore() {
    local status=$? since="$trial_start"
    trap - EXIT
    if v dominfo "$domain" >/dev/null 2>&1; then
        v shutdown "$domain" >/dev/null 2>&1 || true
        for _ in {1..15}; do
            v dominfo "$domain" >/dev/null 2>&1 || break
            sleep 2
        done
    fi
    if ! v list --name >/dev/null || v dominfo "$domain" >/dev/null 2>&1 || ! host_owns_gpu; then
        printf 'Recovery unverified. Leave %s stopped and inspect %s.\n' "$miner" "$log" >&2
        exit 1
    fi
    if ((reset_changed)); then
        if ! printf '%s' "$reset_methods" >"$pci.0/reset_method"; then
            if printf '%s' default >"$pci.0/reset_method" &&
               [[ " $(cat "$pci.0/reset_method") " == *" flr "* ]]; then
                printf 'Kernel default reset methods on %s are now: %s\n' "$slot" "$(cat "$pci.0/reset_method")"
            else
                printf 'Could not restore reset methods for %s\n' "$slot" >&2
                status=1
            fi
        fi
    fi
    if ((persistence_changed)); then
        nvidia-smi -i "$gpu" -pm 1 >>"$host_log" 2>&1 || status=1
    fi
    if [[ $(docker inspect -f '{{.State.Running}}' "$miner") != true ]]; then
        since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
        docker start "$miner" >/dev/null || exit 1
        for _ in {1..18}; do
            if docker logs --since "$since" --tail 250 "$miner" 2>&1 |
                 awk '/event=large\.progress .*proof_per_sec=/ { ok=1 } END { exit !ok }'; then
                printf '%s\n' 'Fresh Pearl proof progress observed on the recovered GPU.'
                break
            fi
            sleep 5
        done
        docker logs --since "$since" --tail 250 "$miner" 2>&1 |
            awk '/event=large\.progress .*proof_per_sec=/ { ok=1 } END { exit !ok }' || exit 1
    fi
    printf 'Host drivers recovered; miner running. Console log: %s\n' "$log"
    if (( status == 0 )); then
        local name attempt pending share_start attempts=30
        if [[ ${PCG_REQUIRE_ACCEPTED_SHARES:-1} == 0 ]]; then attempts=1; fi
        for ((attempt=1; attempt<=attempts; attempt++)); do
            pending=()
            for name in "${others[@]}" "$miner"; do
                share_start=$trial_start
                [[ $name != "$miner" ]] || share_start=$since
                if ! docker logs --since "$share_start" --tail 2000 "$name" 2>&1 |
                  awk '/event=submit\.ack .*accepted=true/ { ok=1 } END { exit !ok }'; then
                    pending+=("$name")
                fi
            done
            (("${#pending[@]}" == 0)) && break
            if ((attempt < attempts)); then sleep 10; fi
        done
        if (("${#pending[@]}" > 0)); then
            printf 'Mining running; no fresh accepted share yet: %s\n' "${pending[*]}" >&2
            if ((attempts > 1)); then status=1; fi
        else
            printf '%s\n' 'Fresh accepted shares verified for all five miners.'
        fi
    fi
    exit "$status"
}
trap restore EXIT
snapshot_handles "$gpu_node" "${audio_nodes[@]}" >/dev/null 2> >(tee -a "$host_log" >&2)
echo PCG_STAGE=STOPPING_MINER
docker stop --time 20 "$miner" >/dev/null
echo PCG_STAGE=PREPARING_GPU
audio_holders=$(snapshot_handles "${audio_nodes[@]}" 2> >(tee -a "$host_log" >&2))
[[ -z $audio_holders ]] || { printf 'c1 audio still open; see %s\n' "$host_log" >&2; exit 1; }
daemon=$(systemctl show nvidia-persistenced -p MainPID --value)
for _ in {1..10}; do
    holders=$(snapshot_handles "$gpu_node" 2>>"$host_log")
    transient=0
    for holder in $holders; do
        if [[ "$daemon" != 0 && $holder == "$daemon" ]]; then continue; fi
        process=$(ps -p "$holder" -o comm= || true)
        if [[ -z $process || $process == nvidia-smi ]]; then
            transient=1
        else
            printf 'Unexpected GPU holder PID %s; see %s\n' "$holder" "$host_log" >&2
            exit 1
        fi
    done
    ((transient)) || break
    sleep 1
done
((!transient)) || { printf 'GPU telemetry did not release c1; see %s\n' "$host_log" >&2; exit 1; }
if [[ $persistence == Enabled ]]; then
    # This RPC affects only the selected UUID. Leave the daemon and other devices alone.
    persistence_changed=1
    nvidia-smi -i "$gpu" -pm 0 | tee -a "$host_log"
fi
for _ in {1..10}; do
    holders=$(snapshot_handles "$gpu_node" "${audio_nodes[@]}" 2>>"$host_log")
    [[ -z $holders ]] && break
    sleep 1
done
[[ -z $holders ]] || { printf 'c1 GPU/audio still open; see %s\n' "$host_log" >&2; exit 1; }
printf '%s' flr >"$pci.0/reset_method"
reset_changed=1
verify_other_miners
echo PCG_STAGE=CREATING_VM
echo PCG_STAGE=BOOTING_VM
create_started=$SECONDS
v create --validate "$run_xml"
printf 'libvirt_create_seconds=%s\n' "$((SECONDS - create_started))" | tee -a "$host_log"
if ((live)); then
    for _ in {1..80}; do
        grep -qs GAMING_STREAM_BOOTSTRAPPED "$log" && break
        if grep -am1 -E 'GAMING_STREAM_BOOTSTRAP_FAILED phase=[a-z-]+ exit=[0-9]+' "$log"; then
            exit 1
        fi
        v dominfo "$domain" >/dev/null 2>&1 || exit 1
        sleep 3
    done
    grep -q GAMING_STREAM_BOOTSTRAPPED "$log"
    printf 'Streaming guest bootstrapped: %s. Eight minutes to finish enrollment.\n' "$domain"
    for _ in {1..96}; do
        grep -qs GAMING_STREAM_PUBLISHED "$log" && break
        v dominfo "$domain" >/dev/null 2>&1 || exit 1
        sleep 5
    done
    grep -q GAMING_STREAM_PUBLISHED "$log"
    ticks=1440
    if [[ ${PCG_LEGACY_DOWNLOAD:-0} == 1 ]]; then ticks=8640; fi
    printf 'Stream published. Pilot watchdog: %s hours.\n' "$((ticks / 360))"
    for ((tick=0; tick<ticks; tick++)); do
        v dominfo "$domain" >/dev/null 2>&1 || exit 0
        sleep 10
    done
    exit 0
fi
for _ in {1..84}; do
    grep -q 'GAMING_PCI_PROBE_OK' "$log" && break
    v dominfo "$domain" >/dev/null 2>&1 || break
    sleep 5
done
grep -q 'GAMING_PCI_PROBE_OK' "$log"
for _ in {1..50}; do
    v dominfo "$domain" >/dev/null 2>&1 || break
    sleep 2
done
verify_other_miners
printf 'Guest confirmed RTX 4090, Vulkan and synthetic NVENC.\n'
