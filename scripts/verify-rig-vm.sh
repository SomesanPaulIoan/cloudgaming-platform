#!/bin/bash
# Boot an isolated Linux guest via libvirt and prove userspace over serial.
set -euo pipefail
umask 077
[[ $EUID == 0 && $(hostname -s) =~ ^pilot-ioan-somesan-rig-ai-[1-4]$ ]]
mode=linux
appid=3240220
if [[ $# != 0 ]]; then
    [[ ( $# == 3 || $# == 4 ) && $1 == --library && $2 =~ ^[0-9]{1,15}$ && $3 =~ ^(write|read)$ ]]
    build=$2
    mode=$3
    appid=${4:-3240220}
    [[ $appid =~ ^(3240220|271590)$ ]]
fi
[[ -r /dev/kvm && -w /dev/kvm ]]
work=$(mktemp -d /var/tmp/pcg-vm-check.XXXXXXXX)
name="pcg-kvm-check-${work##*.}"
created=0
uri=qemu:///session
owner=${SUDO_USER:?Run the smoke test as a non-root operator through sudo}
[[ $owner == "$(hostname -s)" ]]
chown "$owner:kvm" "$work"
for directory in runtime config cache; do
    install -d -m 0700 -o "$owner" -g kvm "$work/$directory"
done
v() {
    runuser -u "$owner" -g kvm -- env XDG_RUNTIME_DIR="$work/runtime" \
        XDG_CONFIG_HOME="$work/config" XDG_CACHE_HOME="$work/cache" virsh -c "$uri" "$@"
}
cleanup() {
    local rc=$?
    trap - EXIT
    if ((created)); then
        v destroy "$name" >/dev/null 2>&1 || true
        if v dominfo "$name" >/dev/null 2>&1; then
            printf 'Domain still present; evidence retained in %s\n' "$work" >&2
            exit 1
        fi
    fi
    printf 'Smoke-test evidence: %s\n' "$work"
    exit "$rc"
}
trap cleanup EXIT
mkdir -p "$work/initramfs/bin"
busybox=/usr/bin/busybox
if ! file "$busybox" | grep -Eq 'statically linked|static-pie linked'; then
    busybox=/usr/lib/initramfs-tools/bin/busybox
fi
file "$busybox" | grep -Eq 'statically linked|static-pie linked'
install -m 0755 "$busybox" "$work/initramfs/bin/busybox"
ln -s busybox "$work/initramfs/bin/sh"
cat >"$work/initramfs/init" <<'INIT'
#!/bin/sh
echo PCG_LINUX_GUEST_READY
INIT
disk_xml=
if [[ $mode != linux ]]; then
    bash "$(dirname -- "$0")/create-game-overlay.sh" "$appid" "$build" "$work"
    chown "$owner:kvm" "$work/game-$appid.qcow2"
    disk_xml="<disk type='file' device='disk'><driver name='qemu' type='qcow2'/><source file='$work/game-$appid.qcow2'/><target dev='vda' bus='virtio'/></disk>"
    printf 'mode=%s\nappid=%s\n' "$mode" "$appid" >>"$work/initramfs/init"
    cat >>"$work/initramfs/init" <<'INIT'
set -e
/bin/busybox mkdir -p /dev /games
/bin/busybox mount -t devtmpfs devtmpfs /dev
/bin/busybox mount -t ext4 /dev/vda /games
test -s "/games/steamapps/appmanifest_$appid.acf"
/bin/busybox grep -q "\"$appid\"" "/games/steamapps/appmanifest_$appid.acf"
if [ "$appid" = 271590 ]; then
    test -s '/games/steamapps/common/Grand Theft Auto V/GTA5.exe'
else
    test -d '/games/steamapps/common/Grand Theft Auto V Enhanced'
fi
if [ "$mode" = write ]; then
    printf isolated > /games/.pcg-isolation-test
    /bin/busybox sync
else
    test ! -e /games/.pcg-isolation-test
fi
echo PCG_LIBRARY_GUEST_READY
INIT
fi
printf '%s\n' 'exec /bin/busybox sleep 90' >>"$work/initramfs/init"
chmod 0755 "$work/initramfs/init"
(cd "$work/initramfs" && find . -print0 | cpio --quiet --null -o -H newc) >"$work/initramfs.cpio"
install -m 0640 -g kvm "/boot/vmlinuz-$(uname -r)" "$work/vmlinuz"
chgrp kvm "$work/initramfs.cpio"
chmod 0640 "$work/initramfs.cpio"
cat >"$work/domain.xml" <<XML
<domain type='kvm'>
  <name>$name</name>
  <memory unit='MiB'>512</memory>
  <vcpu>1</vcpu>
  <os>
    <type arch='x86_64' machine='q35'>hvm</type>
    <kernel>$work/vmlinuz</kernel>
    <initrd>$work/initramfs.cpio</initrd>
    <cmdline>console=ttyS0 quiet panic=1</cmdline>
  </os>
  <cpu mode='host-passthrough'/>
  <devices>
    <serial type='file'><source path='$work/serial.log'/><target port='0'/></serial>
    <memballoon model='none'/>
    $disk_xml
  </devices>
</domain>
XML
chgrp kvm "$work/domain.xml"
chmod 0640 "$work/domain.xml"
v create --validate "$work/domain.xml"
created=1
marker=PCG_LINUX_GUEST_READY
if [[ $mode != linux ]]; then marker=PCG_LIBRARY_GUEST_READY; fi
for _ in {1..45}; do
    if grep -q "$marker" "$work/serial.log"; then
        printf 'PASS %s %s (%s)\n' "$(hostname -s)" "$marker" "$mode"
        exit 0
    fi
    sleep 1
done
tail -n 12 "$work/serial.log" >&2
exit 1
