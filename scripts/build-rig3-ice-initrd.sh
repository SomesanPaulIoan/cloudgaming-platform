#!/bin/bash
set -euo pipefail
umask 077
[[ $# == 1 ]]
cd -- "$1"
tree=$(mktemp -d)
trap 'rm -rf -- "$tree"' EXIT
mkdir -p "$tree"/{bin,dev,proc,sys,probe/site}
cp ice-peer.py offer sample.h264 "$tree/probe/"
tar -xf site.tar -C "$tree/probe/site"
cp /usr/lib/initramfs-tools/bin/busybox "$tree/bin/busybox"
ln -s busybox "$tree/bin/sh"
cp -r --parents /usr/bin/python3.12 /usr/lib/python3.12 "$tree"
{
    ldd /usr/lib/initramfs-tools/bin/busybox
    ldd /usr/bin/python3.12
    find "$tree/probe/site" -name '*.so' -type f -exec ldd {} \;
    find /usr/lib/python3.12/lib-dynload -name '*.so' -exec ldd {} \;
} | awk '{for(i=1;i<=NF;i++) if ($i ~ /^\//) print $i}' | sort -u |
    while read -r lib; do cp -L --parents "$lib" "$tree"; done
cat >"$tree/init" <<'INIT'
#!/bin/sh
set -eu
/bin/busybox mount -t devtmpfs devtmpfs /dev
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sysfs /sys
/bin/busybox ip link set lo up
/bin/busybox ip link set eth0 up
/bin/busybox ip addr add 172.29.253.2/30 dev eth0
/bin/busybox ip route add 100.106.202.56/32 via 172.29.253.1
PYTHONPATH=/probe/site /usr/bin/python3.12 /probe/ice-peer.py guest /probe || echo PCG_GUEST_ERROR
/bin/busybox reboot -f
INIT
chmod 0755 "$tree/init"
(cd "$tree"; find . -print0 | cpio --quiet --null -o -H newc) | zstd -q -o ice.initrd -f
