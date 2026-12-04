#!/bin/bash
# Provision the same Valve bootstrap referenced by Ubuntu's steam-installer.
set -euo pipefail
case "${1:-}" in
    '') [[ $(id -un) == gaming && $HOME == /home/gaming ]] ;;
    --image-build) [[ $(id -un) == pcg-steam-build && $HOME == /home/pcg-steam-build ]] ;;
    *) exit 1 ;;
esac
root="$HOME/.steam/debian-installation"
prepared=/opt/pcg-steam-client

client_ready() {
    [[ -x $1/steam.sh && -x $1/ubuntu12_32/steam &&
       -x $1/ubuntu12_32/steam-runtime/run.sh && -x $1/ubuntu12_32/steam-runtime/setup.sh ]]
}

client_version() {
    local version
    if [[ -f $1/.pcg-client-version ]]; then
        read -r version <"$1/.pcg-client-version" || return 0
        if [[ $version =~ ^[0-9]{10}$ ]]; then printf '%s\n' "$version"; fi
    fi
    return 0
}

installed_version=$(client_version "$root")
prepared_version=$(client_version "$prepared")
if [[ ${1:-} != --image-build && -s $prepared/package/steam_client_ubuntu12.installed ]] &&
   { [[ -z $prepared_version ]] || [[ -s $prepared/package/steam_client_steamrt64.installed ]]; } &&
   client_ready "$prepared" &&
   { ! client_ready "$root" || [[ $prepared_version > $installed_version ]]; }; then
    shopt -s dotglob nullglob
    for entry in "$prepared"/*; do
        [[ ${entry##*/} == lost+found ]] && continue
        cp -a --reflink=auto -- "$entry" "$root/"
    done
    client_ready "$root"
    exit 0
fi
if client_ready "$root"; then
    exit 0
fi
work=$(mktemp -d)
trap 'unlink "$work/steam.tar.gz" 2>/dev/null || true; unlink "$work/bootstrap.tar.xz" 2>/dev/null || true; rmdir "$work"' EXIT
curl --fail --silent --show-error --location --max-time 30 \
    -o "$work/steam.tar.gz" https://repo.steampowered.com/steam/archive/beta/steam_1.0.0.79.tar.gz
printf '%s  %s\n' '3a0012daf5889311c2e1dcf33a587b409019b66d893a52192df6947e18f1ec46' "$work/steam.tar.gz" | sha256sum -c -
tar -xOzf "$work/steam.tar.gz" steam-launcher/bootstraplinux_ubuntu12_32.tar.xz >"$work/bootstrap.tar.xz"
tar --no-same-owner -xf "$work/bootstrap.tar.xz" -C "$root"
test -x "$root/steam.sh"
