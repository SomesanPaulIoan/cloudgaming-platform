#!/usr/bin/env bash
# Private Windows Setup smoke test on Rig 4, with no network or passthrough.
set -euo pipefail
umask 077
[[ $(hostname -s) == paul-ioan-somesan-rig-ai-4 && $EUID -ne 0 ]]
[[ $# == 1 || ( $# == 3 && $2 == --resume ) ]]
[[ -r /dev/kvm && -w /dev/kvm ]]
media=$(realpath -e -- "$1")
[[ -f $media && $(stat -c %s "$media") == 8225329152 ]]
file -b -- "$media" | grep -Ei 'bootable|ISO 9660|UDF'
[[ $(df -PB1 -- "$(dirname "$media")" | awk 'NR==2 {print $4}') -ge 100000000000 ]]
if [[ $# == 1 ]]; then
    work=$(mktemp -d "$(dirname "$media")/setup.XXXXXXXX")
    mkdir -m 700 "$work/tpm-state"
    cp -- /usr/share/OVMF/OVMF_VARS_4M.ms.fd "$work/vars.fd"
    qemu-img create -q -f qcow2 -o preallocation=off "$work/windows.qcow2" 80000000000
    boot=d
else
    work=$(realpath -e -- "$3")
    [[ $(dirname "$work") == "$(dirname "$media")" && ${work##*/} =~ ^setup\.[[:alnum:]]{8}$ ]]
    [[ -O $work && -f $work/vars.fd && -d $work/tpm-state && -f $work/windows.qcow2 ]]
    boot=c
fi
exec 9>"$work/launch.lock"
flock -n 9
[[ ! -S $work/qmp.sock && ! -S $work/tpm.sock && ! -S $work/vnc.sock ]]
printf 'Evidence directory: %s\n' "$work"
tpm_pid=
qemu_pid=
cleanup() {
    if [[ $qemu_pid ]]; then kill -TERM "$qemu_pid" 2>/dev/null || true; wait "$qemu_pid" || true; fi
    if [[ $tpm_pid ]]; then kill -TERM "$tpm_pid" 2>/dev/null || true; wait "$tpm_pid" || true; fi
    if [[ $qemu_pid && -S $work/vnc.sock ]]; then unlink "$work/vnc.sock"; fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
if command -v swtpm >/dev/null; then
    swtpm_bin=$(command -v swtpm)
else
    deps="$(dirname "$media")/portable-tpm"
    libs="$deps/usr/lib/x86_64-linux-gnu"
    export LD_LIBRARY_PATH="$libs:$libs/swtpm"
    swtpm_bin="$deps/usr/bin/swtpm"
fi
"$swtpm_bin" socket --tpm2 --tpmstate "dir=$work/tpm-state" \
    --ctrl "type=unixio,path=$work/tpm.sock" --log "file=$work/tpm.log" &
tpm_pid=$!
for _ in {1..50}; do [[ ! -S $work/tpm.sock ]] || break; sleep 0.1; done
[[ -S $work/tpm.sock ]]
printf 'Accelerator: kvm\n'
drivers=()
virtio="$(dirname "$media")/virtio.iso"
if [[ -f $virtio && $(stat -c %s "$virtio") == 877373440 ]]; then
    drivers=(-drive "if=ide,index=3,media=cdrom,readonly=on,file=$virtio")
fi
nice -n 15 qemu-system-x86_64 \
    -machine q35,smm=on,accel=kvm -cpu host -m 4096 -smp 2 \
    -global driver=cfi.pflash01,property=secure,value=on \
    -drive if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.ms.fd \
    -drive "if=pflash,format=raw,unit=1,file=$work/vars.fd" \
    -chardev "socket,id=tpm0,path=$work/tpm.sock" -tpmdev emulator,id=tpm0,chardev=tpm0 -device tpm-crb,tpmdev=tpm0 \
    -drive "if=ide,format=qcow2,file=$work/windows.qcow2" \
    -cdrom "$media" "${drivers[@]}" -boot "order=$boot,menu=on" -nic none -device qemu-xhci -device usb-tablet \
    -display "vnc=unix:$work/vnc.sock" -qmp "unix:$work/qmp.sock,server=on,wait=off" \
    >>"$work/qemu.log" 2>&1 &
qemu_pid=$!
printf 'QEMU PID: %s\n' "$qemu_pid"
wait "$qemu_pid"
