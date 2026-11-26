#!/bin/bash
set -euo pipefail
umask 077
case "${1:-580}" in
    580|580-open) gpu_driver="nvidia-driver-${1:-580}" ;;
    *) exit 1 ;;
esac
[[ $# -le 1 ]]
cd -- "$(dirname -- "$0")/.."
work=$(mktemp -d "$PWD/runtime/golden-build.XXXXXXXX")
printf 'Build directory %s\n' "$work"
base="$PWD/runtime/images/ubuntu-24.04-server-cloudimg-amd64.img"
test -f "$base"
(
  cd "$(dirname "$base")"
  gpgv --keyring /usr/share/keyrings/ubuntu-cloudimage-keyring.gpg SHA256SUMS.gpg SHA256SUMS
  awk '$2 ~ /^\*?ubuntu-24.04-server-cloudimg-amd64.img$/ {print}' SHA256SUMS | sha256sum -c -
)
builder=private-cloud-gaming/qemu-builder:local
mkdir "$work/seed"
cp guest/{provision,install-selkies}.sh "$work/seed/"
cp runtime/selkies-package/selkies-2.2.1-ubuntu24.04-amd64.deb "$work/seed/selkies.deb"
digest=c38e9c705f650f8705f61702717e99bec34044c5028fcb8f23a08fe041292c21
asset=sunshine_2026.914.233613-1+ubuntu24.04_amd64.deb
curl -fLsS --retry 2 "https://github.com/SunshineStream/Sunshine/releases/download/v2026.914.233613/${asset/+/%2B}" -o "$work/seed/$asset"
printf '%s  %s\n' "$digest" "$work/seed/$asset" | sha256sum -c -
cat > "$work/seed/meta-data" <<META
instance-id: gaming-build-$(basename "$work")
local-hostname: gaming-build
META
cat > "$work/seed/user-data" <<CLOUD
#cloud-config
users: []
ssh_pwauth: false
disable_root: true
package_upgrade: false
runcmd:
  - |
    set -eu
    mkdir -p /run/gaming-seed
    mount -o ro LABEL=CIDATA /run/gaming-seed
    bash /run/gaming-seed/provision.sh --inside-guest /run/gaming-seed/$asset $digest $gpu_driver
    bash /run/gaming-seed/install-selkies.sh --inside-disposable-guest /run/gaming-seed/selkies.deb
    cloud-init clean --logs --machine-id --seed --configs ssh_config
    rm -f /etc/ssh/ssh_host_* /var/lib/dbus/machine-id
    ln -s /etc/machine-id /var/lib/dbus/machine-id
    sync
    echo GAMING_IMAGE_PROVISIONED >/dev/ttyS0
    systemctl poweroff
CLOUD
# Bind only the build workspace and the read-only signed base. No GPU or host sockets.
docker run --rm --device /dev/kvm --group-add "$(stat -c %g /dev/kvm)" --cpus 6 --memory 13g --user "$(id -u):$(id -g)" \
  --cap-drop ALL --security-opt no-new-privileges \
  --mount "type=bind,src=$work,dst=/build" \
  --mount "type=bind,src=$base,dst=/input/ubuntu.img,readonly" \
  --workdir /build "$builder" bash -euc '
  genisoimage -quiet -output seed.iso -volid CIDATA -joliet -rock seed
  qemu-img convert -f qcow2 -O qcow2 /input/ubuntu.img golden.qcow2
  qemu-img resize golden.qcow2 32G
  cp /usr/share/OVMF/OVMF_VARS_4M.fd vars.fd
  timeout 45m qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp 6 -m 10G \
    -display none -serial file:serial.log -monitor none -no-reboot \
    -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
    -drive if=pflash,format=raw,file=vars.fd \
    -drive file=golden.qcow2,format=qcow2,if=virtio \
    -drive file=seed.iso,format=raw,media=cdrom,readonly=on \
    -nic user,model=virtio-net-pci
  grep -qx GAMING_IMAGE_PROVISIONED <(tr -d "\r" < serial.log)
  qemu-img check golden.qcow2
  chmod a-w golden.qcow2
'
printf '%s\n' "$gpu_driver" >"$work/driver-profile"
printf 'Provisioned image %s/golden.qcow2\n' "$work"
