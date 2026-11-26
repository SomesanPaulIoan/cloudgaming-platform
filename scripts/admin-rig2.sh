#!/bin/bash
# Operator entry point for Vast retirement and the offline PCI recovery cycle.
set -euo pipefail
umask 077
[[ $EUID == 0 && $(hostname -s) == paul-ioan-somesan-rig-ai-2 ]]
repo=$(cd -- "$(dirname -- "$(realpath -- "$0")")/.." && pwd -P)
exec 8>/run/lock/private-cloud-gaming-admin-rig2.lock
flock -n 8
usage() {
  printf '%s\n' 'Usage: admin-rig2.sh --confirmed-no-contracts | --resume-pci | --restore-vast /var/backups/private-cloud-gaming-vast.ID' >&2
  exit 2
}
if [[ ${1:-} == --restore-vast ]]; then
  [[ $# == 2 && $2 =~ ^/var/backups/private-cloud-gaming-vast\.[a-zA-Z0-9]+$ ]] || usage
  [[ $(stat -c %u:%a "$2") == 0:700 ]]
  if command -v virsh >/dev/null; then
    [[ -z $(virsh -c qemu:///system list --name) ]]
  fi
  (cd "$2" && sha256sum -c SHA256SUMS)
  tar --acls --xattrs --numeric-owner -C / -xzf "$2/vast-host.tar.gz"
  systemctl daemon-reload
  systemctl enable --now vastai.service vast_metrics.service
  exit
fi
[[ $# == 1 && ( $1 == --confirmed-no-contracts || $1 == --resume-pci ) ]] || usage

artifacts="$repo/runtime/pci-smoke/c5318fb4-65e2-43ca-9222-628988eaa616"
golden="$repo/runtime/golden-build.Zinqngp7/golden.qcow2"
debs="$repo/runtime/hypervisor-debs"
pilot=/var/lib/libvirt/images/gaming-pilot
hook_path=/etc/libvirt/hooks/qemu
[[ -r $golden && -r $artifacts/domain.xml && -r $artifacts/probe.iso ]]
[[ -z $(find /etc/libvirt/hooks -maxdepth 1 -type f ! -name qemu -print) ]]
if [[ -e $hook_path ]]; then
  [[ $(sha256sum "$hook_path" | awk '{print $1}') == '0bc9a37993cc3bfad9a3a1192903f2bf55646f377f36ec548b62e55aaf706565' ]]
fi
# Budget the backing copy plus the full virtual capacity, preserving 20% free.
read -r total available < <(df -B1 --output=size,avail /var/lib | tail -1)
(( available - 262000000000 >= total / 5 ))
if [[ $1 == --confirmed-no-contracts ]]; then
  bash "$repo/scripts/remove-vast-host.sh" --confirmed-no-contracts
fi
for unit in vastai.service vast_metrics.service vastai_bouncer.service; do
  [[ $(systemctl show -p LoadState --value "$unit") == not-found ]]
done

if ! dpkg-query -W -f='${Status}' libvirt-daemon-system 2>/dev/null | grep -qx 'install ok installed'; then
  [[ ! -e /usr/sbin/policy-rc.d && ! -L /usr/sbin/policy-rc.d ]]
  (
    cd "$debs"
    shopt -s nullglob
    packages=(./*.deb)
    [[ ${#packages[@]} == 21 ]]
    sha256sum -c SHA256SUMS
    for archive in "${packages[@]}"; do
      name=$(dpkg-deb -f "$archive" Package)
      if dpkg-query -W -f='${Status}' "$name" 2>/dev/null | grep -qx 'install ok installed'; then
        printf 'Existing package %s requires operator review.\n' "$name" >&2
        exit 1
      fi
    done
    dpkg --no-act --install "${packages[@]}"
    # Suppress only service starts by the new libvirt packages or by their dnsmasq hook.
    (set -o noclobber; cat >/usr/sbin/policy-rc.d <<'POLICY'
#!/bin/sh
case "$1" in
  libvirtd|virtlogd|virtlockd|libvirt-guests|dnsmasq|libvirtd.service|virtlogd.service|virtlockd.service|libvirt-guests.service|dnsmasq.service) exit 101 ;;
esac
exit 0
POLICY
    )
    trap 'rm -f -- /usr/sbin/policy-rc.d' EXIT
    chmod 0755 /usr/sbin/policy-rc.d
    dpkg --install "${packages[@]}"
    # The installation created the default network. Keep it disabled before first daemon start.
    autostart=/etc/libvirt/qemu/networks/autostart/default.xml
    if [[ -L $autostart && $(readlink -f "$autostart") == /etc/libvirt/qemu/networks/default.xml ]]; then
      rm -- "$autostart"
    fi
    [[ ! -e $autostart && ! -L $autostart ]]
  )
fi

# Resume only on the first networkless domain, with no running libvirt networks.
[[ -z $(find /etc/libvirt/qemu/networks/autostart -mindepth 1 -maxdepth 1 -print 2>/dev/null || true) ]]
systemctl daemon-reload
systemctl start virtlogd libvirtd
[[ -z $(virsh -c qemu:///system net-list --name) ]]
virsh -c qemu:///system domcapabilities >/dev/null
[[ -z $(virsh -c qemu:///system list --all --name) ]]
if [[ ! -e $pilot ]]; then
  install -d -m 0755 "$pilot"
  install -m 0444 "$golden" "$pilot/golden.qcow2"
  install -m 0444 "$artifacts/probe.iso" "$pilot/probe.iso"
  python3 - "$artifacts/domain.xml" "$pilot" <<'PY' >"$pilot/domain.xml"
import sys
from xml.etree import ElementTree as ET
tree = ET.parse(sys.argv[1])
for node in tree.findall("./devices/disk/source"):
    node.set("file", sys.argv[2] + "/" + node.attrib["file"].rsplit("/", 1)[-1])
print(ET.tostring(tree.getroot(), encoding="unicode"))
PY
fi
[[ -f $pilot/domain.xml && -f $pilot/probe.iso && -f $pilot/golden.qcow2 ]]
if [[ -f $pilot/session.qcow2 ]]; then
  previous=$(mktemp -d "$pilot/previous.XXXXXXXX")
  mv -- "$pilot/session.qcow2" "$previous/"
fi
qemu-img create -f qcow2 -F qcow2 -b "$pilot/golden.qcow2" "$pilot/session.qcow2" 250000000000
# The audited old hook can bind arbitrary GPU addresses on release. Quarantine it for this pilot.
if [[ -e $hook_path ]]; then
  hook_backup=$(mktemp -d /var/backups/private-cloud-gaming-hook.XXXXXXXX)
  mv -- "$hook_path" "$hook_backup/qemu"
  printf 'Existing reset hook saved and disabled at %s/qemu\n' "$hook_backup"
  systemctl restart libvirtd
fi
bash "$repo/scripts/rig2-pci-smoke.sh" "$pilot/domain.xml"
