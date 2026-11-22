#!/bin/bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
[[ $# == 1 || ( $# == 2 && ( $2 == --network || $2 == --browser-image ) ) ]]
docker_network=none
qemu_restrict=on
if [[ $# == 2 ]]; then
    docker_network=bridge
    qemu_restrict=off
fi
disk_bytes=${PCG_VERIFY_DISK_BYTES:-250000000000}
[[ $disk_bytes == 250000000000 || $disk_bytes == 60000000000 ]]
golden=$(realpath -- "$1")
[[ -f "$golden" && $(stat -c %a "$golden") == 444 ]]
work=$(mktemp -d "$PWD/runtime/golden-verify.XXXXXXXX")
mkdir "$work/seed"
printf 'instance-id: %s\nlocal-hostname: golden-verify\n' "$(basename "$work")" >"$work/seed/meta-data"
cat >"$work/seed/network-config" <<'NET'
version: 2
ethernets:
  diagnostic:
    match:
      name: "en*"
    optional: true
    dhcp4: false
    dhcp6: false
NET
cat >"$work/seed/user-data" <<'CLOUD'
#cloud-config
users: []
ssh_pwauth: false
disable_root: true
runcmd:
  - |
    set -eu
    exec >/dev/ttyS0 2>&1
    for pkg in ubuntu-desktop-minimal steam-installer sunshine qemu-guest-agent; do
      test "$(dpkg-query -W -f='${Status}' "$pkg")" = 'install ok installed'
    done
    modinfo nvidia >/dev/null
    printf 'GAMING_NVIDIA_MODULE_LICENSE=%s\n' "$(modinfo -F license nvidia)" >/dev/ttyS0
    test "$(lsblk -bndo SIZE /dev/vda)" = 250000000000
    test ! -e /var/lib/tailscale/tailscaled.state
    getent passwd gaming && exit 1
    echo GAMING_IMAGE_CLONE_OK >/dev/ttyS0
    systemctl poweroff
CLOUD
sed -i "s/250000000000/$disk_bytes/" "$work/seed/user-data"
if [[ $docker_network == bridge ]]; then
    sed -i 's/dhcp4: false/dhcp4: true/' "$work/seed/network-config"
    sed -i '/    systemctl poweroff/d' "$work/seed/user-data"
    if [[ $2 == --browser-image ]]; then
        cat >>"$work/seed/user-data" <<'BROWSER'
    test "$(dpkg-query -W -f='${Status} ${Version}' selkies)" = 'install ok installed 2.2.1-1~ubuntu24.04'
    test -x /opt/pcg-steam-client/ubuntu12_32/steam
    test -s /opt/pcg-steam-client/package/steam_client_ubuntu12.installed
    test ! -e /opt/pcg-steam-client/config
    if getent passwd pcg-steam-build; then exit 1; fi
    echo GAMING_BROWSER_PREINSTALLED_OK
BROWSER
    fi
    cat >>"$work/seed/user-data" <<'NETCHECK'
    timeout 20 sh -c 'until ip -4 route show default | grep -q default; do sleep 1; done'
    curl -fsS --max-time 20 https://store.steampowered.com/ -o /dev/null
    echo GAMING_NETWORK_OK "$(cut -d" " -f1 /proc/uptime)"
    systemctl poweroff
NETCHECK
fi
docker run --rm --device /dev/kvm --group-add "$(stat -c %g /dev/kvm)" \
  --network "$docker_network" --env "QEMU_RESTRICT=$qemu_restrict" --env "DISK_BYTES=$disk_bytes" --cpus 4 --memory 8g --user "$(id -u):$(id -g)" \
  --cap-drop ALL --security-opt no-new-privileges \
  --mount "type=bind,src=$work,dst=/build" \
  --mount "type=bind,src=$golden,dst=/input/golden.qcow2,readonly" \
  --workdir /build private-cloud-gaming/qemu-builder:local bash -euc '
  genisoimage -quiet -output seed.iso -volid CIDATA -joliet -rock seed
  qemu-img create -f qcow2 -F qcow2 -b /input/golden.qcow2 clone.qcow2 "$DISK_BYTES"
  cp /usr/share/OVMF/OVMF_VARS_4M.fd vars.fd
  timeout 5m qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp 4 -m 6G \
    -display none -serial file:serial.log -monitor none -no-reboot \
    -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
    -drive if=pflash,format=raw,file=vars.fd \
    -drive file=clone.qcow2,format=qcow2,if=virtio \
    -drive file=seed.iso,format=raw,media=cdrom,readonly=on -nic user,model=virtio-net-pci,restrict="$QEMU_RESTRICT",ipv6=off
  grep -qx GAMING_IMAGE_CLONE_OK <(tr -d "\r" < serial.log)
  if [[ $QEMU_RESTRICT == off ]]; then grep -a "^GAMING_NETWORK_OK " serial.log; fi
'
printf 'Verified clone in %s\n' "$work"
