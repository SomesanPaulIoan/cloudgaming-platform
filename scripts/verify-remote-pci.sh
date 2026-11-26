#!/bin/bash
# Isolated PCI visibility test for the approved candidate on each remote rig.
set -Eeu -o pipefail
trap 'echo "PCI probe failed at line $LINENO" >&2' ERR
umask 077
[[ $EUID == 0 && $# -le 5 ]]
boot_trial=${5:-}
[[ -z $boot_trial || $boot_trial == --approved-boot-gpu ]]
gateway_probe=${4:-}
[[ -z $gateway_probe || $gateway_probe == --gateway-probe || $gateway_probe == --webrtc-probe || $gateway_probe == --webrtc-wire-probe || $gateway_probe == --webrtc-mac-probe || $gateway_probe == --webrtc-public-probe || $gateway_probe == --webrtc-internet-probe ]]
mode=${3:-desktop}
[[ $mode == desktop || ( $mode == browser && -n ${2:-} ) ]]
ubuntu_stage=${2:-}
host=$(hostname -s)
if [[ -n $boot_trial ]]; then
    [[ $host == paul-ioan-somesan-rig-ai-1 && ${1:-} == 65 && $mode == browser && -n $ubuntu_stage ]]
    [[ -z $gateway_probe || ( $gateway_probe == --webrtc-internet-probe &&
        $ubuntu_stage =~ ^/var/lib/pcg-rig-worker/sessions/session\.[a-zA-Z0-9_]{8}$ ) ]]
fi
if [[ -n $gateway_probe ]]; then
    [[ $mode == browser && ( $host == *-3 || ( ( $host == *-1 || $host == *-4 ) && $gateway_probe == --webrtc-internet-probe ) ) ]]
fi
tap_probe=0
if [[ $gateway_probe == --webrtc-mac-probe || $gateway_probe == --webrtc-public-probe || $gateway_probe == --webrtc-internet-probe ]]; then
    if [[ $gateway_probe == --webrtc-internet-probe ]]; then
        # The pilot lock gives one session exclusive use of the rig's media port.
        if [[ $host == *-1 ]]; then [[ $1 =~ ^(17|b3|b4)$ || -n $boot_trial ]]; else [[ $1 =~ ^(01|41|42|81|c1)$ ]]; fi
    else
        [[ $1 == c1 ]]
    fi
    tap_probe=1
fi
if [[ -n $ubuntu_stage ]]; then
    [[ $host =~ ^paul-ioan-somesan-rig-ai-[134]$ ]]
    if [[ -n $boot_trial && -z $gateway_probe ]]; then
        [[ $ubuntu_stage == /root/pcg-boot-gpu/staging && ! -L $ubuntu_stage &&
           $(stat -c '%u:%a' "$ubuntu_stage") == 0:700 ]]
    else
        if [[ $ubuntu_stage =~ ^/var/lib/pcg-rig-worker/sessions/session\.[a-zA-Z0-9_]{8}$ ]]; then
            [[ ! -L $ubuntu_stage && $(stat -c '%u:%a' "$ubuntu_stage") == 0:700 &&
                $gateway_probe == --webrtc-internet-probe ]]
        else
            [[ $ubuntu_stage =~ ^/home/"$host"/pcg-golden-staging\.[a-zA-Z0-9]{8}$ ]]
        fi
    fi
    if [[ $host == *-1 ]]; then [[ $1 =~ ^(17|b3|b4)$ || -n $boot_trial ]]; else [[ $1 =~ ^(01|41|42|81|c1)$ ]]; fi
fi
# A registered Vast host may receive work between a local check and PCI detach.
if [[ $host == *-3 || $host == *-4 ]]; then
    for unit in vastai vast_metrics; do
        if systemctl is-active --quiet "$unit"; then
            echo "GPU trial blocked: Vast service $unit is active on $host." >&2
            exit 1
        fi
    done
fi
case "$(hostname -s)" in
    paul-ioan-somesan-rig-ai-1)
        slot=${1:-17}
        case "$slot" in
            65) [[ -n $boot_trial ]]; gpu=GPU-e2a3a153-00dc-ac83-badb-ce72f77e37bd ;;
            17) gpu=GPU-c4883078-f9cb-def5-46a3-559bfc229111 ;;
            b3) gpu=GPU-3dd0c76b-d954-4dc9-7b87-1b2384b322ae ;;
            b4) gpu=GPU-efdf3787-4161-781d-77eb-2a325347a6bd ;;
            *) exit 1 ;;
        esac
        group_members="0000:$slot:00.0 0000:$slot:00.1"
        other_miners=(pearl-gpu-17 pearl-gpu-65 pearl-gpu-b3 pearl-gpu-b4)
        ;;
    paul-ioan-somesan-rig-ai-3)
        slot=${1:-c1}
        case "$slot" in
            01) gpu=GPU-15f5fa6c-2058-17c3-89f8-dc2075380927; bridge=00:01 ;;
            41) gpu=GPU-5c86d729-b623-7d02-7b9f-dd6e25035c7d; bridge=40:01 ;;
            42) gpu=GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f; bridge=40:03 ;;
            81) gpu=GPU-2804e3f2-bcc7-950c-3c56-103474b7ae03; bridge=80:03 ;;
            c1) gpu=GPU-8939991c-0fdf-e964-83bb-0350e4382890; bridge=c0:01 ;;
            *) exit 1 ;;
        esac
        group_members="0000:$bridge.0 0000:$bridge.1 0000:$slot:00.0 0000:$slot:00.1"
        other_miners=(pearl-gpu-01 pearl-gpu-41 pearl-gpu-42 pearl-gpu-81 pearl-gpu-c1)
        ;;
    paul-ioan-somesan-rig-ai-4)
        slot=${1:-c1}
        case "$slot" in
            01) gpu=GPU-771d085f-6921-12e9-2f44-df31e78fdec8; bridge=00:01 ;;
            41) gpu=GPU-56ecb253-e236-149b-015c-315783c66531; bridge=40:01 ;;
            42) gpu=GPU-14adb696-1c6e-c7a8-e4f1-306bfb82118a; bridge=40:03 ;;
            81) gpu=GPU-bb8fe53c-aa4c-5a3d-ffa6-0377b25d678c; bridge=80:03 ;;
            c1) gpu=GPU-665ab39b-4d12-ebd5-ebe4-08920b21dbc7; bridge=c0:01 ;;
            *) exit 1 ;;
        esac
        group_members="0000:$bridge.0 0000:$bridge.1 0000:$slot:00.0 0000:$slot:00.1"
        other_miners=(pearl-gpu-01 pearl-gpu-41 pearl-gpu-42 pearl-gpu-81 pearl-gpu-c1)
        ;;
    *) exit 1 ;;
esac

if [[ ${PCG_ISOLATED_PCI:-0} == 0 ]]; then
    ! pgrep -x libvirtd >/dev/null
    ! pgrep -x qemu-system-x86 >/dev/null
    exec unshare --mount --propagation private bash -c '
        set -euo pipefail
        umask 077
        work=$(mktemp -d /var/tmp/pcg-pci-namespace.XXXXXXXX)
        mkdir "$work/config" "$work/config/hooks" "$work/run" "$work/state"
        chmod 0755 "$work/state"
        qemu_user=libvirt-qemu
        if ! getent passwd "$qemu_user" >/dev/null; then qemu_user=$(hostname -s); fi
        getent passwd "$qemu_user" >/dev/null
        printf "%s\n" "user = \"$qemu_user\"" "group = \"kvm\"" >"$work/config/qemu.conf"
        for mountpoint in /run/libvirt /var/lib/libvirt; do
            if [[ ! -d $mountpoint ]]; then install -d -m 0755 "$mountpoint"; fi
        done
        library=/var/lib/libvirt/images/gaming-pilot/library
        library_bound=0
        if [[ $5 == --webrtc-internet-probe && -r $3/game-build ]]; then
            [[ -d $library && ! -L $library && $(stat -c %u "$library") == 0 ]]
            exposed="$work/state/images/gaming-pilot/library"
            install -d -m 0755 "$exposed"
            mount --bind "$library" "$exposed"
            mount -o remount,bind,ro,nosuid,nodev,noexec "$exposed"
            library_bound=1
        fi
        mount --bind "$work/config" /etc/libvirt
        mount --bind "$work/run" /run/libvirt
        mount --rbind "$work/state" /var/lib/libvirt
        close_namespace() {
            for service in virtlogd virtlockd; do
                if [[ -f $work/$service.pid ]]; then kill "$(cat "$work/$service.pid")" 2>/dev/null || true; fi
            done
            umount -R /var/lib/libvirt
            if ((library_bound)); then umount "$exposed"; fi
            umount /run/libvirt
            umount /etc/libvirt
        }
        trap close_namespace EXIT
        /usr/sbin/virtlogd -d -t 120 -p "$work/virtlogd.pid"
        /usr/sbin/virtlockd -d -t 120 -p "$work/virtlockd.pid"
        PCG_ISOLATED_PCI=1 PCG_TEST_QEMU_USER="$qemu_user" bash "$1" "$2" "$3" "$4" "$5" "$6"
    ' _ "$(realpath -- "$0")" "$slot" "$ubuntu_stage" "$mode" "$gateway_probe" "$boot_trial"
fi

exec 9>/run/lock/pcg-remote-pci-check.lock
flock -n 9
pci="/sys/bus/pci/devices/0000:$slot:00"
miner="pearl-gpu-$slot"
if [[ -n $boot_trial ]]; then
    # Require the exact audited bridge and its two direct PCI children.
    parent=$(dirname "$(readlink -f "$pci.0")")
    [[ ${parent##*/} == 0000:64:00.0 ]]
    [[ $(dirname "$(readlink -f "$pci.1")") == "$parent" ]]
    [[ $(find "$parent" -mindepth 1 -maxdepth 1 -type d -name '????:??:??.?' -printf '%f\n' | sort | paste -sd ' ' -) == "$group_members" ]]
    [[ $(cat "$pci.0/boot_vga") == 1 && $(basename "$(readlink -f "$pci.0/iommu_group")") == 5 ]]
    [[ -z $(cat /proc/fb) && $(cat /sys/class/vtconsole/vtcon0/name) == '(S) dummy device' ]]
    [[ -z $(find /sys/bus/platform/devices -maxdepth 1 -name '*framebuffer*' -print -quit) ]]
    systemctl is-active --quiet ssh.socket
    systemctl is-active --quiet tailscaled
else
    [[ $(cat "$pci.0/boot_vga") == 0 ]]
fi
[[ $(ls "$pci.0/iommu_group/devices" | paste -sd ' ' -) == "$group_members" ]]
[[ $(readlink -f "$pci.0/iommu_group") == "$(readlink -f "$pci.1/iommu_group")" ]]
[[ $(basename "$(readlink -f "$pci.0/driver")") == nvidia ]]
[[ $(basename "$(readlink -f "$pci.1/driver")") == snd_hda_intel ]]
original_reset=$(cat "$pci.0/reset_method")
[[ " $original_reset " == *" flr "* ]]
[[ -c /dev/kvm && ! -S /run/libvirt/libvirt-sock ]]
if [[ -n $ubuntu_stage ]]; then
    [[ $(nproc) -ge 4 ]]
    awk '/^MemAvailable:/ {ok = $2 >= 20*1024*1024} END {exit !ok}' /proc/meminfo
fi
! pgrep -x libvirtd >/dev/null
[[ -z $(find /etc/libvirt/hooks -mindepth 1 -print 2>/dev/null || true) ]]
for directory in /etc/libvirt/qemu/autostart /etc/libvirt/qemu/networks/autostart; do
    if [[ -d $directory ]]; then [[ -z $(find "$directory" -mindepth 1 -print) ]]; fi
done
[[ $(docker inspect -f '{{.State.Running}} {{json .HostConfig.DeviceRequests}}' "$miner") == "true [{\"Driver\":\"\",\"Count\":0,\"DeviceIDs\":[\"$gpu\"],\"Capabilities\":[[\"gpu\"]],\"Options\":{}}]" ]]
declare -A miner_starts=()
for name in "${other_miners[@]}"; do
    [[ $name == "$miner" ]] && continue
    [[ $(docker inspect -f '{{.State.Running}}' "$name") == true ]]
    miner_starts[$name]=$(docker inspect -f '{{.State.StartedAt}}' "$name")
done
previous_miner_start=$(docker inspect -f '{{.State.StartedAt}}' "$miner")
persistent=$(nvidia-smi -i "$gpu" --query-gpu=persistence_mode --format=csv,noheader)
minor=$(awk -F: '/^Device Minor:/ {gsub(/[[:space:]]/,"",$2);print $2}' "/proc/driver/nvidia/gpus/0000:$slot:00.0/information")
[[ $minor =~ ^[0-9]+$ && -c /dev/nvidia$minor ]]
device="/dev/nvidia$minor"
vendor=$(cat "$pci.0/vendor")
graphics=$(cat "$pci.0/device")
audio=$(cat "$pci.1/device")
work=$(mktemp -d /var/tmp/pcg-remote-pci.XXXXXXXX)
chmod 0755 "$work"
name="pcg-remote-pci-${work##*.}"
v() { virsh -c "qemu:///system?socket=$work/libvirt-sock" "$@"; }
started=0
stopped=0
changed_reset=0
changed_persistence=0
detached=()
vfio_node="/dev/vfio/$(basename "$(readlink -f "$pci.0/iommu_group")")"
vfio_permissions=
relay_pid=
relay_socket=
operator=${PCG_TEST_QEMU_USER:-$(hostname -s)}
[[ $operator == libvirt-qemu || $operator == "$(hostname -s)" ]]
getent passwd "$operator" >/dev/null
pcg_ice_owned=0
pcg_steam_owned=0
cleanup() {
    local rc=$? function original running_domains
    trap - EXIT
    if ((pcg_ice_owned)); then
        echo PCG_PILOT_TEARDOWN
        pcg_ice_revoke || rc=1
    fi
    if [[ -n $relay_pid ]]; then kill "$relay_pid" || true; wait "$relay_pid" || true; fi
    if [[ -n $relay_socket && -S $relay_socket ]]; then rm -- "$relay_socket"; fi
    if ((started)); then
        if [[ -n $ubuntu_stage ]] && v dominfo "$name" >/dev/null 2>&1; then
            if [[ -n ${game_app_id:-} ]]; then
                # End the diagnostic graphical session before QEMU reaches PCI poweroff.
                timeout 40s python3 "$ubuntu_stage/scripts/guest_exec.py" \
                    --diagnostic-socket "$work/libvirt-sock" "$name" -- \
                    /usr/bin/systemctl stop pcg-browser-desktop.service gdm.service nvidia-persistenced.service ||
                    echo 'Guest graphical quiesce not confirmed' >&2
            fi
            v shutdown "$name" --mode agent >/dev/null 2>&1 || v shutdown "$name" --mode acpi >/dev/null || true
            for _ in {1..45}; do
                if ! v dominfo "$name" >/dev/null 2>&1; then break; fi
                sleep 2
            done
        fi
        if v dominfo "$name" >/dev/null 2>&1; then
            echo 'Guest shutdown deadline exceeded. Stopping the disposable diagnostics VM.' >&2
            v destroy "$name" || rc=1
            if [[ -n $ubuntu_stage ]]; then rc=1; fi
        fi
        if v dominfo "$name" >/dev/null 2>&1; then exit 1; fi
    fi
    if ((pcg_steam_owned)); then pcg_steam_cleanup || rc=1; fi
    if ((pcg_ice_owned)); then
        pcg_ice_remove || rc=1
        iptables -S DOCKER-USER >"$work/docker-user.after"
        if cmp "$work/docker-user.before" "$work/docker-user.after" &&
            ! ip link show dev pcgice3 >/dev/null 2>&1 &&
            ! nft list table inet "$pcg_ice_table" >/dev/null 2>&1; then
            echo 'Media rules and TAP rolled back.'
        else
            rc=1
        fi
    fi
    if [[ -n $boot_trial ]] && ((stopped)); then
        if ! running_domains=$(v list --name) || [[ -n $running_domains ]] ||
           pgrep -f '(^|/)(qemu-system-[^ ]+|qemu-kvm)( |$)' >/dev/null ||
           { [[ -c $vfio_node ]] && fuser -s "$vfio_node"; }; then
            echo 'Could not prove QEMU and VFIO are idle. Refusing reattach.' >&2
            exit 1
        fi
    fi
    if (("${#detached[@]}")); then
        if [[ -c $vfio_node && -n $vfio_permissions ]]; then
            read -r vfio_uid vfio_gid vfio_mode <<<"$vfio_permissions"
            chown "$vfio_uid:$vfio_gid" "$vfio_node" && chmod "$vfio_mode" "$vfio_node" || rc=1
        fi
        for function in "${detached[@]}"; do
            if [[ -n $boot_trial ]]; then
                case "$function" in
                    pci_0000_65_00_0) original=nvidia ;;
                    pci_0000_65_00_1) original=snd_hda_intel ;;
                esac
                if [[ $(basename "$(readlink -f "$pci.${function##*_}/driver")") == "$original" && $(cat "$pci.${function##*_}/driver_override") == '(null)' ]]; then
                    continue
                fi
            fi
            v nodedev-reattach "$function" >/dev/null || rc=1
        done
    fi
    if ((stopped)); then
        if [[ $(basename "$(readlink -f "$pci.0/driver")") != nvidia ||
              $(basename "$(readlink -f "$pci.1/driver")") != snd_hda_intel ]]; then
            printf '%s\n' 'GPU recovery not verified. Miner left stopped.' >&2
            exit 1
        fi
        if ((changed_reset)) && ! { printf '%s' "$original_reset" >"$pci.0/reset_method"; } 2>/dev/null; then
            if printf '%s' default >"$pci.0/reset_method" && [[ $(cat "$pci.0/reset_method") == flr ]]; then
                echo 'Kernel default reset method after reattach: flr.'
            else
                rc=1
            fi
        fi
        if ((changed_persistence)); then nvidia-smi -i "$gpu" -pm 1 >/dev/null || rc=1; fi
        if [[ $(docker inspect -f '{{.State.Running}}' "$miner") != true ]]; then
            docker start "$miner" >/dev/null || rc=1
        fi
        if [[ $(docker inspect -f '{{.State.Running}}' "$miner") == true ]] &&
           nvidia-smi -i "$gpu" --query-gpu=uuid --format=csv,noheader | grep -Fxq "$gpu"; then
            echo 'GPU returned to NVIDIA and its Pearl container is running.'
        else
            rc=1
        fi
    fi
    for other in "${!miner_starts[@]}"; do
        if [[ $(docker inspect -f '{{.State.Running}} {{.State.StartedAt}}' "$other") != "true ${miner_starts[$other]}" ]]; then
            echo "Unexpected change in sibling miner $other" >&2
            rc=1
        fi
    done
    if [[ -f $work/libvirtd.pid ]]; then
        daemon=$(cat "$work/libvirtd.pid")
        if [[ $(ps -p "$daemon" -o comm=) == libvirtd ]]; then kill "$daemon" || rc=1; fi
    fi
    if ((stopped)) && [[ -n $ubuntu_stage ]]; then
        local new_miner_start accepted=0
        new_miner_start=$(docker inspect -f '{{.State.StartedAt}}' "$miner")
        if [[ $(docker inspect -f '{{.State.Running}}' "$miner") == true && $new_miner_start != "$previous_miner_start" ]]; then
            for _ in {1..40}; do
                if docker logs --since "$new_miner_start" --tail 3500 "$miner" 2>&1 |
                    awk '/event=submit.ack .*accepted=true/{ok=1} END {exit !ok}'; then
                    echo "Fresh accepted share from $miner."
                    accepted=1
                    break
                fi
                sleep 10
            done
        fi
        if ((!accepted)); then echo "Fresh accepted share not verified for $miner" >&2; rc=1; fi
    fi
    printf 'Evidence: %s\n' "$work"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
mkdir -p "$work/initramfs/bin"
install -m 0755 /usr/lib/initramfs-tools/bin/busybox "$work/initramfs/bin/busybox"
ln -s busybox "$work/initramfs/bin/sh"
printf '#!/bin/sh\nvendor=%s\ngraphics=%s\naudio=%s\n' "$vendor" "$graphics" "$audio" >"$work/initramfs/init"
cat >>"$work/initramfs/init" <<'INIT'
set -e
g=0
a=0
/bin/busybox mkdir -p /sys
/bin/busybox mount -t sysfs sysfs /sys
for pci in /sys/bus/pci/devices/*; do
    [ "$(/bin/busybox cat "$pci/vendor")" = "$vendor" ] || continue
    id=$(/bin/busybox cat "$pci/device")
    if [ "$id" = "$graphics" ]; then g=1; fi
    if [ "$id" = "$audio" ]; then a=1; fi
done
[ "$g:$a" = 1:1 ]
echo PCG_PHYSICAL_GPU_AND_AUDIO
exec /bin/busybox sleep 90
INIT
chmod 0755 "$work/initramfs/init"
(cd "$work/initramfs" && find . -print0 | cpio --quiet --null -o -H newc) >"$work/initramfs.cpio"
chmod 0644 "$work/initramfs.cpio"
install -m 0644 "/boot/vmlinuz-$(uname -r)" "$work/vmlinuz"
cat >"$work/libvirtd.conf" <<CONF
unix_sock_dir = "$work"
unix_sock_rw_perms = "0700"
unix_sock_ro_perms = "0700"
auth_unix_rw = "none"
auth_unix_ro = "none"
CONF
(umask 022; /usr/sbin/libvirtd --daemon --timeout 180 --config "$work/libvirtd.conf" --pid-file "$work/libvirtd.pid")
v domcapabilities >/dev/null
[[ -z $(v list --all --name) && -z $(v net-list --name) ]]
cat >"$work/domain.xml" <<XML
<domain type='kvm'>
 <name>$name</name><memory unit='MiB'>512</memory><vcpu>1</vcpu>
 <os firmware='efi'>
  <type arch='x86_64' machine='q35'>hvm</type>
  <firmware><feature enabled='no' name='secure-boot'/></firmware>
  <kernel>$work/vmlinuz</kernel><initrd>$work/initramfs.cpio</initrd>
  <cmdline>console=ttyS0,115200 earlycon=uart8250,io,0x3f8,115200 panic=1</cmdline>
 </os>
 <features><acpi/><apic/></features><cpu mode='host-passthrough'/>
 <devices>
  <serial type='file'><source path='$work/serial.log'/><target port='0'/></serial>
  <video><model type='none'/></video>
  <hostdev mode='subsystem' type='pci' managed='no'><source><address domain='0x0000' bus='0x$slot' slot='0x00' function='0x0'/></source><rom bar='off'/></hostdev>
  <hostdev mode='subsystem' type='pci' managed='no'><source><address domain='0x0000' bus='0x$slot' slot='0x00' function='0x1'/></source></hostdev>
 </devices>
</domain>
XML
if [[ -n $ubuntu_stage ]]; then
    [[ $PCG_ISOLATED_PCI == 1 ]]
    # The source stays read-only. Only isolated DHCP is available to the guest.
    [[ -f $ubuntu_stage/golden.qcow2 && ! -L $ubuntu_stage/golden.qcow2 ]]
    [[ -f $ubuntu_stage/$mode.iso && ! -L $ubuntu_stage/$mode.iso ]]
    # Reject truncated media or a text file containing the build output path.
    if [[ $(dd if="$ubuntu_stage/$mode.iso" bs=1 skip=32769 count=5 status=none) != CD001 ]]; then
        echo 'Diagnostic seed is not an ISO9660 image.' >&2
        exit 1
    fi
    if [[ $mode == browser ]]; then
        export PYTHONPATH="$ubuntu_stage/python-deps"
        python3 -c 'import aiohttp, socket; assert hasattr(socket, "AF_VSOCK")'
        [[ -c /dev/vhost-vsock ]]
        if ((tap_probe)); then
            [[ -f $ubuntu_stage/stream_relay.py && ! -L $ubuntu_stage/stream_relay.py ]]
        fi
    fi
    cp --sparse=always --reflink=auto "$ubuntu_stage/golden.qcow2" "$work/golden.qcow2"
    chmod 0444 "$work/golden.qcow2"
    install -m 0444 "$ubuntu_stage/$mode.iso" "$work/desktop.iso"
    desktop_bytes=250000000000
    if [[ -f $ubuntu_stage/steam-import.raw && ! -L $ubuntu_stage/steam-import.raw ]]; then
        desktop_bytes=60000000000
        read -r total free < <(df -B1 --output=size,avail "$work" | tail -1)
        ((free - desktop_bytes >= total / 5 + 10000000000))
    fi
    qemu-img create -f qcow2 -F qcow2 -b "$work/golden.qcow2" "$work/desktop.qcow2" "$desktop_bytes"
    chown "$operator:kvm" "$work/desktop.qcow2"
    chmod 0600 "$work/desktop.qcow2"
    game_app_id=
    game_build=
    if [[ $gateway_probe == --webrtc-internet-probe && -f $ubuntu_stage/game-build && ! -L $ubuntu_stage/game-build ]]; then
        read -r game_app_id game_build extra <"$ubuntu_stage/game-build"
        [[ -z $extra ]]
        case "$game_app_id/$game_build" in
            3240220/25971420|271590/24129523) ;;
            *) exit 2 ;;
        esac
        # The library must already be promoted and verified on this host.
        if [[ ! -f $ubuntu_stage/steam-import.raw ]]; then
            bash "$ubuntu_stage/scripts/create-game-overlay.sh" "$game_app_id" "$game_build" "$work"
            chown "$operator:kvm" "$work/game-$game_app_id.qcow2"
        fi
    fi
    if [[ -f $ubuntu_stage/steam-import.raw && ! -L $ubuntu_stage/steam-import.raw ]]; then
        [[ $(hostname -s) == *-rig-ai-3 && $game_app_id == 271590 ]]
        [[ $(stat -c '%u:%a:%s' "$ubuntu_stage/steam-import.raw") == 0:600:700000000000 ]]
        ln -- "$ubuntu_stage/steam-import.raw" "$work/steam-import.raw"
    fi
    python3 - "$work/domain.xml" "$work" "$mode" "$gateway_probe" "$game_app_id" "$game_build" <<'PYXML'
from pathlib import Path
import sys
import re
from xml.etree import ElementTree as ET
path, work, mode, probe, game_app_id, game_build = sys.argv[1:]
tree = ET.parse(path)
root = tree.getroot()
root.find("memory").text = "16384"
root.find("vcpu").text = "8"
os_node = root.find("os")
for node in ("kernel", "initrd", "cmdline"):
    os_node.remove(os_node.find(node))
devices = root.find("devices")
for device, target, bus, filename, fmt in (
    ("disk", "vda", "virtio", "desktop.qcow2", "qcow2"),
    ("cdrom", "sda", "sata", "desktop.iso", "raw"),
):
    disk = ET.SubElement(devices, "disk", type="file", device=device)
    ET.SubElement(disk, "driver", name="qemu", type=fmt)
    ET.SubElement(disk, "source", file=f"{work}/{filename}")
    ET.SubElement(disk, "target", dev=target, bus=bus)
    if device == "cdrom":
        ET.SubElement(disk, "readonly")
if game_app_id and Path(work, f"game-{game_app_id}.qcow2").is_file():
    game_disk = ET.SubElement(devices, "disk", type="file", device="disk")
    ET.SubElement(game_disk, "driver", name="qemu", type="qcow2")
    ET.SubElement(game_disk, "source", file=f"{work}/game-{game_app_id}.qcow2")
    backing = ET.SubElement(game_disk, "backingStore", type="file")
    ET.SubElement(backing, "format", type="qcow2")
    directory = f"/var/lib/libvirt/images/gaming-pilot/library/{game_app_id}/{game_build}"
    source = ET.SubElement(backing, "source", file=f"{directory}/base.qcow2")
    ET.SubElement(source, "seclabel", model="dac", relabel="no")
    ET.SubElement(backing, "backingStore")
    ET.SubElement(game_disk, "target", dev="vdb", bus="virtio")
if Path(work, "steam-import.raw").is_file():
    disk = ET.SubElement(devices, "disk", type="file", device="disk")
    ET.SubElement(disk, "driver", name="qemu", type="raw")
    ET.SubElement(disk, "source", file=f"{work}/steam-import.raw")
    ET.SubElement(disk, "target", dev="vdc", bus="virtio")
if probe in {"--webrtc-mac-probe", "--webrtc-public-probe", "--webrtc-internet-probe"}:
    interface = ET.SubElement(devices, "interface", type="ethernet")
    ET.SubElement(interface, "target", dev="pcgice3", managed="no")
    if game_app_id:
        ET.SubElement(interface, "mac", address="52:54:00:72:30:01")
        egress = ET.SubElement(devices, "interface", type="ethernet")
        ET.SubElement(egress, "target", dev="pcgsteam3", managed="no")
        ET.SubElement(egress, "mac", address="52:54:00:72:30:02")
        ET.SubElement(egress, "model", type="virtio")
    ET.SubElement(interface, "model", type="virtio")
else:
    qemu_uri = "http://libvirt.org/schemas/domain/qemu/1.0"
    ET.register_namespace("qemu", qemu_uri)
    command = ET.SubElement(root, f"{{{qemu_uri}}}commandline")
    network = "user,id=pcg_dhcp,restrict=on,ipv6=off"
    if probe == "--webrtc-wire-probe":
        network += ",hostfwd=udp:100.123.210.104:52000-10.0.2.15:52000"
    for arg in ("-netdev", network, "-device", "virtio-net-pci,netdev=pcg_dhcp,bus=pcie.0,addr=0x1e"):
        ET.SubElement(command, f"{{{qemu_uri}}}arg", value=arg)
if mode == "browser":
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
    vsock = ET.SubElement(devices, "vsock", model="virtio")
    ET.SubElement(vsock, "cid", auto="yes")
    channel = ET.SubElement(devices, "channel", type="unix")
    ET.SubElement(channel, "target", type="virtio", name="org.qemu.guest_agent.0")
tree.write(path)
PYXML
fi
if ((tap_probe)); then
    source "$(dirname -- "$(realpath -- "$0")")/rig3-ice-tap-policy.sh"
    if [[ $gateway_probe == --webrtc-internet-probe ]]; then
        pcg_ice_rules internet "$work/policy.nft" internet
    elif [[ $gateway_probe == --webrtc-public-probe ]]; then
        [[ -f $ubuntu_stage/public-client && ! -L $ubuntu_stage/public-client ]]
        public_client=$(cat "$ubuntu_stage/public-client")
        pcg_ice_rules "$public_client" "$work/policy.nft" public
    else
        pcg_ice_rules 100.103.226.64 "$work/policy.nft"
    fi
    pcg_ice_preflight "$work/policy.nft"
    iptables -S DOCKER-USER >"$work/docker-user.before"
    if [[ -n ${game_app_id:-} ]]; then
        source "$(dirname -- "$(realpath -- "$0")")/rig3-steam-egress.sh"
        pcg_steam_prepare "$ubuntu_stage/steam-egress.json" "$work/steam-egress.nft"
    fi
    pcg_ice_apply "$work/policy.nft" "$operator"
    if [[ -n ${game_app_id:-} ]]; then pcg_steam_start "$operator"; fi
    pilot_deadline=$((SECONDS + 900))
    if [[ $ubuntu_stage == /var/lib/pcg-rig-worker/sessions/* ]]; then pilot_deadline=0; fi
fi
if ((tap_probe)); then echo PCG_PILOT_MINER_STOPPING; fi
stopped=1
docker stop --time 20 "$miner" >/dev/null
if [[ $persistent == Enabled ]]; then
    changed_persistence=1
    nvidia-smi -i "$gpu" -pm 0 >/dev/null
fi
nodes=("$device")
if [[ -n $boot_trial ]]; then
    for node in "$pci.0"/drm/card[0-9]* "$pci.0"/drm/renderD*; do
        [[ -f $node/dev ]] || continue
        [[ -c /dev/dri/${node##*/} ]]
        nodes+=("/dev/dri/${node##*/}")
    done
fi
for card in "$pci.1"/sound/card*; do
    [[ -d $card ]] || continue
    for file in /dev/snd/controlC"${card##*card}" /dev/snd/*C"${card##*card}"D*; do
        if [[ -c $file ]]; then nodes+=("$file"); fi
    done
done
for _ in {1..12}; do
    pids=$(fuser "${nodes[@]}" 2>/dev/null || true)
    [[ -z $pids ]] && break
    sleep 1
done
[[ -z $pids ]] || { echo "GPU or audio still held by $pids" >&2; exit 1; }
printf '%s\n' flr >"$pci.0/reset_method"
changed_reset=1
if ((tap_probe)); then echo PCG_PILOT_GPU_PREPARING; fi
for function in "pci_0000_${slot}_00_0" "pci_0000_${slot}_00_1"; do
    if [[ -n $boot_trial ]]; then detached+=("$function"); fi
    v nodedev-detach "$function" >/dev/null
    if [[ -z $boot_trial ]]; then detached+=("$function"); fi
done
udevadm settle --timeout=5
[[ -c $vfio_node ]]
vfio_permissions=$(stat -c '%u %g %a' "$vfio_node")
chown "$operator:kvm" "$vfio_node"
chmod 0660 "$vfio_node"
# The EXIT trap must discover a domain even if a signal arrives during virsh create.
if ((tap_probe)); then echo PCG_PILOT_VM_CREATING; fi
started=1
v create --validate "$work/domain.xml"
if ((tap_probe)); then echo PCG_PILOT_VM_BOOTING; fi
if [[ $mode == browser ]]; then
    origin=https://paul-ioan-somesan-rig-ai-2.tailc9a2e1.ts.net
    session=$(cat "$ubuntu_stage/stream-session")
    [[ $session =~ ^[0-9a-f-]{36}$ ]]
    for _ in {1..165}; do
        if ((tap_probe)) && [[ -e $ubuntu_stage/stop-webrtc-pilot ]]; then exit 0; fi
        if grep -qs GAMING_STREAM_BOOTSTRAPPED "$work/serial.log"; then
            if [[ $gateway_probe == --webrtc-probe ]]; then
                cd "$ubuntu_stage"
                runner=(python3 scripts/guest_exec.py --diagnostic-socket "$work/libvirt-sock" "$name" --)
                if ! "${runner[@]}" /opt/selkies/bin/python /run/browser-seed/webrtc-local-probe.py; then
                    "${runner[@]}" /usr/bin/ip -brief address || true
                    "${runner[@]}" /usr/bin/journalctl -u pcg-browser-desktop -n 35 --no-pager || true
                    exit 1
                fi
                exit 0
            fi
            cid=$(v dumpxml "$name" | python3 -c 'import sys,xml.etree.ElementTree as E; print(E.parse(sys.stdin).find("devices/vsock/cid").get("address"))')
            cd "$ubuntu_stage"
            relay_dir="$work/relay"
            relay_options=()
            if [[ -n $gateway_probe ]]; then
                rig_uid=$(id -u "$host")
                relay_dir="/run/user/$rig_uid/pcg-browser"
                [[ -d $relay_dir && ! -L $relay_dir && $(stat -c '%u:%a' "$relay_dir") == "$rig_uid:700" ]]
                relay_options=(--owner "$rig_uid")
            else
                mkdir -m 0700 "$relay_dir"
            fi
            candidate="$relay_dir/$session.sock"
            [[ ! -e $candidate && ! -L $candidate ]]
            relay_socket="$candidate"
            python3 stream_relay.py "$relay_dir" "$session" "$cid" "${relay_options[@]}" &
            relay_pid=$!
            for _ in {1..25}; do
                [[ -S $relay_socket ]] && break
                sleep 0.2
            done
            if ((tap_probe)); then
                [[ -S $relay_socket ]]
                kill -0 "$relay_pid"
                echo PCG_PILOT_STREAM_PREPARING
                runner=(python3 scripts/guest_exec.py --diagnostic-socket "$work/libvirt-sock" "$name" --)
                "${runner[@]}" /usr/bin/nvidia-smi --query-gpu=name,utilization.gpu,temperature.gpu --format=csv,noheader
                "${runner[@]}" /usr/bin/ss -H -lun "sport = :$pcg_ice_port" | grep -F "172.29.253.2:$pcg_ice_port"
                echo 'GATEWAY_PROBE_READY'
                next_save=$((SECONDS + 180))
                checkpoint() {
                    [[ $pilot_deadline == 0 && ${game_app_id:-} == 3240220 ]] || return 0
                    local draft
                    draft=$(mktemp "$ubuntu_stage/.save.XXXXXXXX")
                    if timeout 30s "${runner[@]}" /usr/sbin/runuser -u gaming -- /usr/bin/env HOME=/home/gaming \
                        /usr/bin/python3 /run/browser-seed/gta-save-files.py snapshot >"$draft"; then
                        mv -T -- "$draft" "$ubuntu_stage/save-checkpoint.json"
                        echo PCG_SAVE_CHECKPOINT
                    else
                        unlink "$draft"
                        echo 'Save checkpoint pending; private overlay retained' >&2
                    fi
                }
                while ((pilot_deadline == 0 || SECONDS < pilot_deadline)) && [[ ! -e $ubuntu_stage/stop-webrtc-pilot ]] &&
                    v dominfo "$name" >/dev/null 2>&1; do
                    if ((SECONDS >= next_save)); then checkpoint; next_save=$((SECONDS + 180)); fi
                    sleep 2
                done
                checkpoint
                exit 0
            fi
            if [[ $gateway_probe == --webrtc-wire-probe ]]; then
                [[ -S $relay_socket ]]
                echo 'GATEWAY_PROBE_READY'
                sleep 65
                exit 0
            fi
            python3 scripts/browser_probe.py "$relay_socket" "$session" "$origin" "$name" \
                --diagnostic-socket "$work/libvirt-sock"
            echo 'PASS: Ubuntu Selkies delivered actual video over the local vsock relay with NVENC.'
            if [[ -n $gateway_probe ]]; then
                echo 'GATEWAY_PROBE_READY'
                sleep 45
            fi
            exit 0
        fi
        if ! v dominfo "$name" >/dev/null 2>&1; then break; fi
        sleep 2
    done
    tail -n 30 "$work/serial.log" >&2
    exit 1
fi
if [[ -n $ubuntu_stage ]]; then
    for _ in {1..180}; do
        if grep -qs GAMING_DESKTOP_PROBE_OK "$work/serial.log"; then
            echo 'PASS: installed Ubuntu desktop, NVIDIA, Vulkan and NVENC.'
            exit 0
        fi
        if ! v dominfo "$name" >/dev/null 2>&1; then break; fi
        sleep 2
    done
    tail -n 30 "$work/serial.log" >&2
    exit 1
fi
for _ in {1..30}; do
    if grep -qs PCG_PHYSICAL_GPU_AND_AUDIO "$work/serial.log" ||
       { grep -qFs "[${vendor#0x}:${graphics#0x}]" "$work/serial.log" &&
         grep -qFs "[${vendor#0x}:${audio#0x}]" "$work/serial.log"; }; then
        echo 'PASS: isolated KVM guest sees the selected NVIDIA GPU and its audio function.'
        exit 0
    fi
    sleep 1
done
tail -n 15 "$work/serial.log" >&2
exit 1
