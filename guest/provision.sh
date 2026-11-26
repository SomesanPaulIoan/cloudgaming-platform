#!/bin/bash
# Run only inside an Ubuntu Noble image build environment.
set -euo pipefail
[[ ${1:-} == --inside-guest && ( $# == 3 || $# == 4 ) ]]
driver=${4:-nvidia-driver-580}
case "$driver" in
    nvidia-driver-580|nvidia-driver-580-open) ;;
    *) exit 1 ;;
esac
systemd-detect-virt --quiet --vm
[[ $(. /etc/os-release && echo "$VERSION_CODENAME") == noble ]]
sunshine_package=$2
printf '%s  %s\n' "$3" "$sunshine_package" | sha256sum -c -
export DEBIAN_FRONTEND=noninteractive
dpkg --add-architecture i386
apt-get update
echo 'steam steam/question select I AGREE' | debconf-set-selections
echo 'steam steam/license note' | debconf-set-selections
apt-get install -y "linux-headers-$(uname -r)" ubuntu-desktop-minimal "$driver" libnvidia-gl-580:i386 \
  steam-installer qemu-guest-agent vulkan-tools mesa-utils ffmpeg "$sunshine_package"
systemctl enable qemu-guest-agent
