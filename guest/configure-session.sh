#!/bin/bash
# Executes inside a disposable guest after its network has been isolated.
set -euo pipefail
[[ ( $# == 2 || ( $# == 3 && ($3 == --gta-pilot || $3 == --gta-legacy-pilot) ) ) &&
   $1 == --inside-disposable-guest && $2 =~ ^(DP|HDMI)-[0-9]+$ ]]
systemd-detect-virt --quiet --vm
model=${PCG_EXPECTED_GPU:-NVIDIA GeForce RTX 4090}
case "$model" in
    'NVIDIA GeForce RTX 4080'|'NVIDIA GeForce RTX 4080 SUPER'|'NVIDIA GeForce RTX 4090'|'NVIDIA GeForce RTX 5080') ;;
    *) exit 1 ;;
esac
nvidia-smi --query-gpu=name --format=csv,noheader | grep -Fx -- "$model"
[[ $(nvidia-smi --query-gpu=uuid --format=csv,noheader | wc -l) == 1 ]]
getent passwd gaming >/dev/null || useradd --create-home --shell /bin/bash gaming
passwd -l gaming
if [[ -e /run/browser-seed/isolated-multivm ]]; then
    # Every allowed device is provided by the active local seat via logind.
    [[ $(id -gn gaming) == gaming ]]
    usermod -G '' gaming
    # Override inherited image entries after all sudoers includes.
    sudoers=$(mktemp /etc/pcg-sudoers.XXXXXXXX)
    cat /etc/sudoers >"$sudoers"
    printf '\n%s\n' 'gaming ALL=(ALL:ALL) !ALL' >>"$sudoers"
    chmod 0440 "$sudoers"
    visudo -cf "$sudoers" >/dev/null
    mv -T -- "$sudoers" /etc/sudoers
    if sudo -n -l -U gaming -- /usr/bin/true >/dev/null 2>&1 ||
       runuser -u gaming -- sudo -n -- /usr/bin/true >/dev/null 2>&1; then
        echo "The session account has sudo privileges" >&2
        exit 1
    fi
    chmod 0700 /home/gaming
    install -d -m 0755 /etc/polkit-1/rules.d
    cat >/etc/polkit-1/rules.d/00-pcg-unprivileged-session.rules <<'POLKIT'
polkit.addRule(function(action, subject) {
    if (subject.user == "gaming") {
        return polkit.Result.NO;
    }
});
POLKIT
    systemctl mask ssh.service ssh.socket
    for unit in ssh.service ssh.socket; do
        if systemctl is-active --quiet "$unit"; then
            systemctl stop "$unit"
        fi
    done
    passwd -l root
fi
install -d -m 0755 /etc/X11/xorg.conf.d
python3 "$(dirname -- "$0")/make-edid.py" > /etc/X11/pcgaming-virtual.edid
cat >/etc/X11/xorg.conf.d/91-gaming-nvidia.conf <<XORG
Section "Device"
    Identifier "Gaming NVIDIA"
    Driver "nvidia"
    Option "AllowEmptyInitialConfiguration" "True"
    Option "ConnectedMonitor" "$2"
    Option "CustomEDID" "$2:/etc/X11/pcgaming-virtual.edid"
    Option "MetaModes" "$2: 1920x1080 +0+0"
EndSection
Section "Screen"
    Identifier "Gaming Screen"
    Device "Gaming NVIDIA"
    DefaultDepth 24
    SubSection "Display"
        Depth 24
        Modes "1920x1080"
    EndSubSection
EndSection
XORG
cat >/etc/gdm3/custom.conf <<'GDM'
[daemon]
WaylandEnable=false
AutomaticLoginEnable=true
AutomaticLogin=gaming
GDM
install -d -o gaming -g gaming -m 0700 /home/gaming/.config
install -d -o gaming -g gaming -m 0700 /home/gaming/.config/sunshine /home/gaming/.config/autostart
install -m 0600 -o gaming -g gaming /dev/stdin /home/gaming/.config/sunshine/sunshine.conf <<'SUN'
capture = x11
encoder = nvenc
upnp = disabled
# Streaming is enabled explicitly when the per-session Tailscale IPv4 exists.
bind_address = 127.0.0.1
SUN
install -m 0644 -o gaming -g gaming /dev/stdin /home/gaming/.config/autostart/gaming-sunshine.desktop <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Sunshine
Exec=/usr/bin/sunshine
Terminal=false
DESKTOP
if [[ -n ${3:-} ]]; then
    appid=3240220
    if [[ $3 == --gta-legacy-pilot ]]; then appid=271590; fi
    if [[ $appid == 3240220 && -r /run/browser-seed/session ]] && command -v dconf >/dev/null; then
        install -d -m 0755 /etc/dconf/profile /etc/dconf/db/pcg.d/locks
        printf '%s\n' 'user-db:user' 'system-db:pcg' >/etc/dconf/profile/user
        cat >/etc/dconf/db/pcg.d/00-lockdown <<'DCONF'
[org/gnome/desktop/lockdown]
disable-command-line=true
disable-log-out=true
DCONF
        printf '%s\n' '/org/gnome/desktop/lockdown/disable-command-line' \
            '/org/gnome/desktop/lockdown/disable-log-out' >/etc/dconf/db/pcg.d/locks/00-lockdown
        dconf update
    fi
    bash "$(dirname -- "$0")/mount-game-library.sh" "$appid"
    # GNOME checks this per-user marker before starting its welcome wizard.
    runuser -u gaming -- touch /home/gaming/.config/gnome-initial-setup-done
fi
if [[ -e /run/browser-seed/isolated-multivm ]]; then
    player_uid=$(id -u gaming)
    mount -o remount,nosuid /
    findmnt -n -o OPTIONS --mountpoint / | grep -Eq '(^|,)nosuid(,|$)'
    for unit in "user@$player_uid.service" gdm3.service; do
        install -d -m 0755 "/etc/systemd/system/$unit.d"
        cat >"/etc/systemd/system/$unit.d/pcg-player-network.conf" <<'UNIT'
[Service]
RestrictAddressFamilies=~AF_VSOCK
NoNewPrivileges=yes
UNIT
    done
    cat >"/etc/systemd/system/user@$player_uid.service.d/pcg-no-new-privileges.conf" <<'UNIT'
[Service]
CapabilityBoundingSet=
UNIT
    cat >/etc/X11/Xsession.d/98-pcg-no-new-privileges <<'XSESSION'
if [ "$(id -un)" = gaming ]; then
    STARTUP="/usr/bin/setpriv --no-new-privs -- $STARTUP"
fi
XSESSION
    systemctl stop gdm3
    systemctl stop "user@$player_uid.service"
    systemctl daemon-reload
fi
modprobe uinput
systemctl restart gdm3
