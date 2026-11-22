#!/bin/bash
# Refresh the disposable browser base. No GPU, library, account disks or host secrets.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
base=${1:-/var/lib/libvirt/images/gaming-pilot/golden.qcow2}
[[ $# -le 1 && $base == /* && -f $base && ! -L $base ]]
work=$(mktemp -d "$PWD/runtime/browser-refresh.XXXXXXXX")
echo "Refresh directory: $work"
mkdir "$work/seed"
sed '/^    dhcp4: true$/a\    optional: true' guest/stream-network-config >"$work/seed/network-config"
cp guest/{install-selkies,install-steam-bootstrap}.sh "$work/seed/"
cp runtime/selkies-package/selkies-2.2.1-ubuntu24.04-amd64.deb "$work/seed/selkies.deb"
printf 'instance-id: %s\nlocal-hostname: pcg-image-refresh\n' "${work##*/}" >"$work/seed/meta-data"
cat >"$work/seed/user-data" <<'CLOUD'
#cloud-config
users: []
ssh_pwauth: false
disable_root: true
runcmd:
  - |
    set -eu
    trap 'if test -f /run/pcg-steam-update.log; then tail -35 /run/pcg-steam-update.log >/dev/ttyS0; fi; echo GAMING_BROWSER_IMAGE_REFRESH_FAILED >/dev/ttyS0; systemctl poweroff' EXIT
    mkdir -p /run/refresh-seed
    mount -o ro LABEL=CIDATA /run/refresh-seed
    apt-get update -qq
    apt-get install -y --no-install-recommends xvfb xauth
    bash /run/refresh-seed/install-selkies.sh --inside-disposable-guest /run/refresh-seed/selkies.deb
    # This is a fresh client-only user. It never receives a Steam login.
    useradd --create-home pcg-steam-build
    client=/home/pcg-steam-build/.steam/debian-installation
    install -d -m 0700 -o pcg-steam-build -g pcg-steam-build "$(dirname "$client")" "$client"
    runuser -u pcg-steam-build -- env HOME=/home/pcg-steam-build \
        bash /run/refresh-seed/install-steam-bootstrap.sh --image-build
    runuser -u pcg-steam-build -- env HOME=/home/pcg-steam-build \
        timeout 180 xvfb-run -a dbus-run-session -- "$client/steam.sh" -forcesteamupdate -exitsteam \
        >/run/pcg-steam-update.log 2>&1
    test -s "$client/package/steam_client_ubuntu12.installed"
    grep -Eiq 'update complete|launching steam|starting SteamRT|nothing to do' /run/pcg-steam-update.log
    # Import only the official client payload and updater's installed manifest.
    target=/opt/pcg-steam-client
    test ! -e "$target/config/loginusers.vdf"
    install -d -m 0755 "$target"
    for name in steam.sh ubuntu12_32 ubuntu12_64 linux32 linux64 public resource steamui clientui graphics bin; do
        if test -e "$client/$name"; then cp -a -- "$client/$name" "$target/"; fi
    done
    install -d "$target/package"
    install -m 0644 "$client/package/steam_client_ubuntu12.installed" "$target/package/"
    test -x "$target/steam.sh"
    test -x "$target/ubuntu12_32/steam"
    chmod -R a+rX "$target"
    systemctl mask systemd-networkd-wait-online.service
    userdel -r pcg-steam-build
    cloud-init clean --logs --machine-id --seed --configs ssh_config
    rm -f /etc/ssh/ssh_host_* /var/lib/dbus/machine-id
    ln -s /etc/machine-id /var/lib/dbus/machine-id
    sync
    trap - EXIT
    echo GAMING_BROWSER_IMAGE_REFRESHED >/dev/ttyS0
    systemctl poweroff
CLOUD
docker run --rm --device /dev/kvm --group-add "$(stat -c %g /dev/kvm)" --cpus 3 --memory 8g \
    --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges \
    --mount "type=bind,src=$work,dst=/build" \
    --mount "type=bind,src=$base,dst=/input/golden.qcow2,readonly" \
    --workdir /build private-cloud-gaming/qemu-builder:local bash -euc '
    genisoimage -quiet -output seed.iso -volid CIDATA -joliet -rock seed
    qemu-img create -f qcow2 -F qcow2 -b /input/golden.qcow2 refresh.qcow2
    cp /usr/share/OVMF/OVMF_VARS_4M.fd vars.fd
    timeout 20m qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp 3 -m 6G \
        -display none -serial file:serial.log -monitor none -no-reboot \
        -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
        -drive if=pflash,format=raw,file=vars.fd \
        -drive file=refresh.qcow2,format=qcow2,if=virtio \
        -drive file=seed.iso,format=raw,media=cdrom,readonly=on \
        -nic user,model=virtio-net-pci
    grep -qx GAMING_BROWSER_IMAGE_REFRESHED <(tr -d "\r" < serial.log)
    qemu-img convert -f qcow2 -O qcow2 refresh.qcow2 ready.qcow2
    qemu-img check ready.qcow2
    chmod 0444 ready.qcow2
'
sha256sum "$work/ready.qcow2" >"$work/sha256"
echo "Candidate ready: $work/ready.qcow2"
