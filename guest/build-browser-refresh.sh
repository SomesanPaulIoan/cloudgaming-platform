#!/bin/bash
# Refresh the disposable browser base. No GPU, library, account disks or host secrets.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
base=${1:-/var/lib/libvirt/images/gaming-pilot/golden.qcow2}
[[ $# -le 1 && $base == /* && -f $base && ! -L $base ]]
work=${PCG_STEAM_BUILD_WORK:-}
if [[ -n $work ]]; then
    [[ $work == "$PWD"/runtime/browser-refresh.steam.* && -d $work &&
       ! -L $work && -O $work && -z $(find "$work" -mindepth 1 -print -quit) ]]
else
    work=$(mktemp -d "$PWD/runtime/browser-refresh.XXXXXXXX")
fi
echo "Refresh directory: $work"
mkdir "$work/seed"
sed '/^    dhcp4: true$/a\    optional: true' guest/stream-network-config >"$work/seed/network-config"
# Pin and verify the published Valve bootstrapper before starting the isolated updater.
steam_cdn=https://client-update.steamstatic.com
curl -fsS --max-time 20 "$steam_cdn/steam_client_steamrt64" >"$work/steamrt64-manifest"
awk -F '"' '$2=="version" {print $4; exit}' "$work/steamrt64-manifest" >"$work/seed/steam-version"
[[ $(<"$work/seed/steam-version") =~ ^[0-9]{10}$ ]]
read -r steam_archive steam_sha < <(awk -F '"' '
  $2=="steam_steamrt64" {found=1}
  found && $2=="file" {file=$4}
  found && $2=="sha2" {print file,$4;exit}
' "$work/steamrt64-manifest")
[[ $steam_archive =~ ^steam_steamrt64\.zip\.[0-9a-f]{40}$ && $steam_sha =~ ^[0-9a-f]{64}$ ]]
curl -fsS --max-time 30 "$steam_cdn/$steam_archive" >"$work/steam-bootstrap.zip"
printf '%s  %s\n' "$steam_sha" "$work/steam-bootstrap.zip" | sha256sum -c --status
python3 - "$work/steam-bootstrap.zip" >"$work/seed/steam-executable-sha256" <<'PYZIP'
from hashlib import sha256
from sys import argv
from zipfile import ZipFile
with ZipFile(argv[1]) as archive:
    print(sha256(archive.read("ubuntu12_32/steam")).hexdigest())
PYZIP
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
        timeout --kill-after=10 220 xvfb-run -a dbus-run-session -- \
        /usr/games/steam -forcesteamupdate -forcepackagedownload -exitsteam \
        >/run/pcg-steam-update.log 2>&1 || test "$?" = 124
    if ! test -s "$client/package/steam_client_steamrt64.installed"; then
        runuser -u pcg-steam-build -- env HOME=/home/pcg-steam-build \
            timeout --kill-after=10 240 xvfb-run -a dbus-run-session -- \
            /usr/games/steam -exitsteam >>/run/pcg-steam-update.log 2>&1 || test "$?" = 124
    fi
    test -s "$client/package/steam_client_ubuntu12.installed"
    printf '%s  %s\n' "$(cat /run/refresh-seed/steam-executable-sha256)" "$client/ubuntu12_32/steam" | sha256sum -c -
    test -d "$client/steamrt64"
    grep -Eiq 'update complete|launching steam|starting SteamRT|nothing to do' /run/pcg-steam-update.log
    # Import only the official client payload and updater's installed manifest.
    target=/opt/pcg-steam-client
    test ! -e "$target/config"
    rm -rf -- "$target"
    install -d -m 0755 "$target"
    for name in steam steam.sh steam_msg.sh steam_subscriber_agreement.txt \
        ubuntu12_32 ubuntu12_64 steamrt32 steamrt64 linux32 linux64 \
        public resource steamui clientui graphics bin controller_base friends legacycompat tenfoot \
        GameOverlayRenderer64.dll steamclient.dll steamclient64.dll fossilize_engine_filters.json \
        ThirdPartyLegalNotices.html ThirdPartyLegalNotices-Chromium.html \
        ThirdPartyLegalNotices.css ThirdPartyLegalNotices.doc; do
        if test -e "$client/$name"; then cp -a -- "$client/$name" "$target/"; fi
    done
    version=$(awk -F '"' '$2=="version" {print $4; exit}' "$client/package/steam_client_steamrt64.manifest")
    test "$version" = "$(cat /run/refresh-seed/steam-version)"
    printf '%s\n' "$version" >"$target/.pcg-client-version"
    install -d "$target/package"
    for name in steam_client_ubuntu12.installed steam_client_steamrt64.installed steam_client_steamrt64.manifest; do
        test -s "$client/package/$name"
        install -m 0644 "$client/package/$name" "$target/package/"
    done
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
    tr -d "\r" </build/serial.log | grep -x GAMING_BROWSER_IMAGE_REFRESHED >/dev/null
    qemu-img convert -f qcow2 -O qcow2 refresh.qcow2 ready.qcow2
    qemu-img check ready.qcow2
    chmod 0444 ready.qcow2
'
sha256sum "$work/ready.qcow2" >"$work/sha256"
echo "Candidate ready: $work/ready.qcow2"
