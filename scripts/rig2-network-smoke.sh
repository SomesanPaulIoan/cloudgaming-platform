#!/bin/bash
set -euo pipefail
umask 077
[[ $EUID == 0 && $(hostname -s) == paul-ioan-somesan-rig-ai-2 ]]
live=0
browser=0
webrtc=${PCG_RIG2_WEBRTC:-0}
[[ $webrtc == 0 || $webrtc == 1 ]]
seed=
machine_id=
game_build=
game_app_id=3240220
compute_profile=standard
if [[ $# == 2 && $1 == --stream ]]; then
    live=1
    seed=$(realpath -e -- "$2")
elif [[ $1 == --browser && $3 =~ ^[0-9a-f-]{36}$ ]]; then
    live=1
    browser=1
    seed=$(realpath -e -- "$2")
    session=$3
    if [[ $# == 6 && $4 == --persistent && $5 =~ ^[1-9][0-9]{0,18}$ ]]; then
        machine_id=$5
        [[ $6 == standard || $6 == performance ]]
        compute_profile=$6
    elif [[ ( $# == 5 || $# == 6 ) && $4 == --library && $5 =~ ^[0-9]{1,15}$ && ${6:-3240220} =~ ^(3240220|271590)$ ]]; then
        game_build=$5
        game_app_id=${6:-3240220}
    else
        [[ $# == 3 ]]
    fi
else
    [[ $# == 0 ]]
fi
repo=$(cd -- "$(dirname -- "$(realpath -- "$0")")/.." && pwd -P)
export PYTHONPATH="$repo"
if ((browser)); then
    [[ $seed =~ ^"$repo"/runtime/browser-seed\.[A-Za-z0-9]{8}/browser\.iso$ ]]
elif ((live)); then
    [[ $seed =~ ^"$repo"/runtime/stream-seed\.[A-Za-z0-9]{8}/stream\.iso$ ]]
else
    seed="$repo/runtime/network-check/network.iso"
fi
if ((live)); then
    [[ $(nproc) -ge 4 ]]
    awk '/^MemAvailable:/ {ok = $2 >= 20*1024*1024} END {exit !ok}' /proc/meminfo
fi
if [[ $compute_profile == performance ]]; then
    [[ $(nproc) -ge 12 ]]
    awk '/^MemAvailable:/ {ok = $2 >= 32*1024*1024} END {exit !ok}' /proc/meminfo
fi
exec 9>/run/lock/private-cloud-gaming-network.lock
flock -n 9
v() { virsh -c qemu:///system "$@"; }
[[ -z $(v list --all --name) && -z $(v net-list --name) ]]
account=pcgaming-sbox
! getent passwd "$account"
! nft list table inet pcgaming_stream 2>/dev/null
pilot=/var/lib/libvirt/images/gaming-pilot
system_bytes=250000000000
if [[ -n $game_build ]]; then
    if [[ $game_app_id == 3240220 && ! -e $pilot/pilot-resume/${session:-none} ]]; then
        system_bytes=60000000000
    fi
    read -r total used available < <(df -B1 --output=size,used,avail "$pilot" | tail -1)
    budget=$((system_bytes + 140000000000))
    if [[ $game_app_id == 271590 ]]; then budget=435000000000; fi
    # Preserve 20% physical headroom, including the filesystem's reserved blocks.
    if ((available < budget || total - used - budget < total / 5)); then
        printf 'Insufficient physical space for both writable guest disks\n' >&2
        exit 1
    fi
fi
if ((webrtc)); then [[ $browser == 1 && -n $game_build ]]; fi
work=$(mktemp -d "$pilot/network.XXXXXXXX")
chmod 0755 "$work"
domain="gaming-${session:-$(cat /proc/sys/kernel/random/uuid)}"
printf 'Pilot workdir: %s\n' "$work"
owned_table=0
owned_account=0
pcg_ice_owned=0
pcg_steam_owned=0
cleanup() {
    local status=$?
    trap - EXIT
    if v dominfo "$domain" >/dev/null 2>&1; then
        v shutdown "$domain" >/dev/null 2>&1 || true
        for _ in {1..40}; do
            v dominfo "$domain" >/dev/null 2>&1 || break
            sleep 2
        done
    fi
    if ! v list --name >/dev/null || v dominfo "$domain" >/dev/null 2>&1; then
        printf 'Preserving egress guard for the live or unverified domain %s\n' "$domain" >&2
        exit 1
    fi
    if [[ -n $game_build ]]; then
        if [[ -f $work/network.iso ]]; then unlink "$work/network.iso" || status=1; fi
        # Preserve both writable disks until the pilot save is committed.
        chmod 0700 "$work" || status=1
        for disk in "$work/network.qcow2" "$work/game-$game_app_id.qcow2"; do
            [[ -f $disk ]] || continue
            chown root:root "$disk" && chmod 0600 "$disk" || status=1
        done
    elif ((browser)) && [[ -z $machine_id ]]; then
        rm -f -- "$work/network.qcow2"
    fi
    if ((pcg_steam_owned)); then pcg_steam_cleanup || status=1; fi
    if ((pcg_ice_owned)); then pcg_ice_remove || status=1; fi
    if ((owned_table)); then
        nft list table inet pcgaming_stream >"$work/egress-counters.txt" || status=1
        nft delete table inet pcgaming_stream || status=1
    fi
    if ((owned_account)); then
        userdel "$account" || status=1
    fi
    printf 'Network pilot evidence: %s\n' "$work"
    exit "$status"
}
trap cleanup EXIT
useradd --system --gid kvm --no-create-home --shell /usr/sbin/nologin "$account"
owned_account=1
uid=$(id -u "$account")
gid=$(id -g "$account")
install -m 0444 "$seed" "$work/network.iso"
disk="$work/network.qcow2"
resume_marker="$pilot/pilot-resume/${session:-none}"
legacy_download=0
gpu_slot=${PCG_GPU_SLOT:-c1}
[[ $gpu_slot =~ ^(01|81|82|c1|c2)$ ]]
if ((!browser)); then [[ $gpu_slot == c1 ]]; fi
if [[ -n $game_build && $game_app_id == 3240220 && -f $resume_marker && ! -L $resume_marker ]]; then
    [[ $(stat -c '%u:%a' "$resume_marker") == 0:600 ]]
    read -r previous old_domain <"$resume_marker"
    [[ $previous =~ ^network\.[A-Za-z0-9]{8}$ && $old_domain =~ ^gaming-[0-9a-f-]{36}$ ]]
    source="$pilot/$previous"
    [[ $(stat -c '%u:%a' "$source") == 0:700 && ! -L $source ]]
    grep -Fq "<name>$old_domain</name>" "$source/domain.xml"
    for name in network.qcow2 game-3240220.qcow2; do
        [[ ! -L $source/$name && $(stat -c '%u:%a' "$source/$name") == 0:600 ]]
        cp --sparse=always --reflink=auto -- "$source/$name" "$work/$name"
        chown "$uid:$gid" "$work/$name"
    done
    printf 'Resuming the authorized pilot disks from %s\n' "$previous"
    legacy_download=1
elif [[ -n $machine_id ]]; then
    disk=$(bash "$repo/scripts/prepare-personal-disk.sh" "$machine_id")
else
    base="$pilot/golden.qcow2"
    if ((browser)); then
        for candidate in golden-browser-v2.qcow2 golden-browser-fast-v1.qcow2; do
            fast_base="$pilot/$candidate"
            if [[ -f $fast_base && ! -L $fast_base && $(stat -c '%a' "$fast_base") == 444 ]]; then
                base="$fast_base"
                break
            fi
        done
    fi
    qemu-img create -f qcow2 -F qcow2 -b "$base" "$disk" "$system_bytes"
fi
if [[ -n $game_build && ! -e $work/game-$game_app_id.qcow2 ]]; then
    bash "$repo/scripts/create-game-overlay.sh" "$game_app_id" "$game_build" "$work"
    chown "$uid:$gid" "$work/game-$game_app_id.qcow2"
fi
python3 - "$pilot/domain.xml" "$work" "$domain" "$uid" "$gid" "$live" "$browser" "$disk" "$compute_profile" "$game_build" "$game_app_id" "$gpu_slot" "$webrtc" <<'PY'
import sys
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from scripts.stream_vm_config import render, nft_rules
base, location, name, uid, gid, live, browser, system_disk, compute_profile, game_build, game_app_id, gpu_slot, webrtc = sys.argv[1:]
work = Path(location)
root = ET.fromstring(render(base, int(uid), int(gid)))
root.find("name").text = name
root.find("uuid").text = name.removeprefix("gaming-")
devices = root.find("devices")
for hostdev in devices.findall("hostdev"):
    address = hostdev.find("source/address")
    if address is None or address.get("bus") != "0xc1":
        raise ValueError("Unexpected template PCI device")
    address.set("bus", "0x" + gpu_slot)
if browser == "1":
    cache = Path("/var/lib/libvirt/images/gaming-pilot/steam-client.current")
    if cache.is_symlink():
        image = cache.resolve(strict=True)
        if (image.parent != cache.parent or not re.fullmatch(r"steam-client-[0-9]{10}-r2\.img", image.name)
                or not image.is_file() or image.stat().st_uid != 0 or image.stat().st_mode & 0o222):
            raise ValueError("Invalid Steam client cache")
        disk = ET.SubElement(devices, "disk", type="file", device="disk")
        ET.SubElement(disk, "driver", name="qemu", type="raw")
        ET.SubElement(disk, "source", file=str(image))
        ET.SubElement(disk, "target", dev="vdh", bus="virtio")
        ET.SubElement(disk, "readonly")
    root.find("vcpu").text = "8"
    ET.SubElement(ET.SubElement(devices, "vsock", model="virtio"), "cid", auto="yes")
if webrtc == "1":
    devices.remove(devices.find("interface"))
    for tap, mac in (("pcgice3", "52:54:00:72:30:01"), ("pcgsteam3", "52:54:00:72:30:02")):
        interface = ET.SubElement(devices, "interface", type="ethernet")
        ET.SubElement(interface, "mac", address=mac)
        ET.SubElement(interface, "target", dev=tap, managed="no")
        ET.SubElement(interface, "model", type="virtio")
if compute_profile == "performance":
    root.find("memory").text = "24576"
    root.find("vcpu").text = "8"
if live == "0":
    root.find("memory").text = "6144"
    root.find("vcpu").text = "2"
    for device in devices.findall("hostdev") + devices.findall("console"):
        devices.remove(device)
for disk in devices.findall("disk"):
    source = str(work / "network.iso") if disk.get("device") == "cdrom" else system_disk
    disk.find("source").set("file", source)
if game_build:
    game_disk = ET.SubElement(devices, "disk", type="file", device="disk")
    ET.SubElement(game_disk, "driver", name="qemu", type="qcow2")
    ET.SubElement(game_disk, "source", file=str(work / f"game-{game_app_id}.qcow2"))
    backing = ET.SubElement(game_disk, "backingStore", type="file")
    ET.SubElement(backing, "format", type="qcow2")
    library_base = work.parent / "library" / game_app_id / game_build / "base.qcow2"
    backing_source = ET.SubElement(backing, "source", file=str(library_base))
    ET.SubElement(backing_source, "seclabel", model="dac", relabel="no")
    ET.SubElement(backing, "backingStore")
    ET.SubElement(game_disk, "target", dev="vdb", bus="virtio")
if live == "0":
    serial = ET.SubElement(devices, "serial", type="pty")
    ET.SubElement(serial, "log", file=str(work / "serial.log"), append="off")
    ET.SubElement(serial, "target", type="isa-serial", port="0")
(work / "domain.xml").write_text(ET.tostring(root, encoding="unicode"))
(work / "egress.nft").write_text(nft_rules(int(uid)))
PY
nft --check --file "$work/egress.nft"
nft --file "$work/egress.nft"
owned_table=1
if ((webrtc)); then
    source "$repo/scripts/rig3-ice-tap-policy.sh"
    source "$repo/scripts/rig3-steam-egress.sh"
    pcg_ice_rules internet "$work/media.nft" internet
    pcg_ice_preflight "$work/media.nft"
    python3 "$repo/scripts/render-rig3-steam-egress.py" --uplink eno1 >"$work/steam-egress.json"
    pcg_steam_prepare "$work/steam-egress.json" "$work/steam.nft"
    pcg_ice_apply "$work/media.nft" "$account"
    pcg_steam_start "$account"
fi
if ((live)); then
    install -m 0700 "$repo/scripts/rig2-pci-smoke.sh" "$work/run.sh"
    bash -n "$work/run.sh"
    PCG_BROWSER="$browser" PCG_LEGACY_DOWNLOAD="$legacy_download" PCG_GPU_SLOT="$gpu_slot" PCG_RIG2_HARDWARE="$repo/scripts/rig2-hardware.json" bash "$work/run.sh" "$work/domain.xml"
    exit
fi
v create --validate "$work/domain.xml"
for _ in {1..90}; do
    grep -qs GAMING_NETWORK_PROBE_OK "$work/serial.log" && break
    v dominfo "$domain" >/dev/null 2>&1 || break
    sleep 3
done
grep -q GAMING_NETWORK_PROBE_OK "$work/serial.log"
printf 'PASS Internet, host isolation and unauthenticated ephemeral daemon.\n'
for _ in {1..40}; do
    v dominfo "$domain" >/dev/null 2>&1 || break
    sleep 2
done
