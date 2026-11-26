#!/bin/bash
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 0 && $(hostname -s) == paul-ioan-somesan-rig-ai-4 ]]
[[ $(dpkg-query -W -f='${Status}' libvirt-daemon-system) == 'install ok unpacked' ]]
[[ ! -e /usr/sbin/policy-rc.d && ! -L /usr/sbin/policy-rc.d ]]
autostart=/etc/libvirt/qemu/networks/autostart/default.xml
[[ ! -e $autostart && ! -L $autostart ]]
units=(libvirtd.service libvirt-guests.service libvirtd-admin.socket libvirtd-ro.socket libvirtd.socket
       virtlockd-admin.socket virtlockd.service virtlockd.socket virtlogd-admin.socket
       virtlogd.service virtlogd.socket)
! pgrep -x libvirtd
for unit in "${units[@]}"; do ! systemctl is-active --quiet "$unit"; done
backup=$(mktemp -d /var/backups/pcg-rig4-libvirt.XXXXXXXX)
tar -C / -cpf "$backup/libvirt-config.tar" etc/libvirt
for unit in "${units[@]}"; do
    printf '%s %s\n' "$unit" "$(systemctl is-enabled "$unit" 2>/dev/null || true)"
done >"$backup/unit-state"
cat >"$backup/policy-rc.d" <<'POLICY'
#!/bin/sh
case "${1##*/}" in libvirt*|virtlockd*|virtlogd*|dnsmasq) exit 101;; esac
exit 0
POLICY
chmod 0755 "$backup/policy-rc.d"
ln -s "$backup/policy-rc.d" /usr/sbin/policy-rc.d
finish() {
    rc=$?
    if [[ -L $autostart && $(readlink -f "$autostart") == /etc/libvirt/qemu/networks/default.xml ]]; then
        mv -T "$autostart" "$backup/default-autostart.xml" || rc=1
    fi
    while read -r unit old; do
        if [[ $old == disabled && $(systemctl is-enabled "$unit" 2>/dev/null || true) == enabled ]]; then
            systemctl disable "$unit" || rc=1
        fi
    done <"$backup/unit-state"
    if [[ $(readlink /usr/sbin/policy-rc.d) == "$backup/policy-rc.d" ]]; then rm /usr/sbin/policy-rc.d; fi
    printf 'Backup: %s\n' "$backup"
    exit "$rc"
}
trap finish EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
trap 'exit 129' HUP
DEBIAN_FRONTEND=noninteractive dpkg --force-confold --configure libvirt-daemon-system
[[ $(dpkg-query -W -f='${Status}' libvirt-daemon-system) == 'install ok installed' ]]
for unit in "${units[@]}"; do ! systemctl is-active --quiet "$unit"; done
