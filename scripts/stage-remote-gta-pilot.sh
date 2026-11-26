#!/bin/bash
# Stage one RTX 5080 WebRTC pilot using the existing verified Blackwell image and dependencies.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
[[ $# == 3 && $1 =~ ^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$ ]]
session=$1
case $2 in
    3240220) build=25971420 ;;
    271590) build=24129523 ;;
    *) exit 2 ;;
esac
appid=$2
template=$3
[[ $template =~ ^/home/(paul-ioan-somesan-rig-ai-([34]))/pcg-golden-staging\.[a-zA-Z0-9]{8}$ ]]
operator=${BASH_REMATCH[1]}
rig=${BASH_REMATCH[2]}
case $rig in
    3) address=100.123.210.104 ;;
    4) address=100.80.13.40 ;;
esac
remote=(ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes
        -o ConnectTimeout=5 -i "$HOME/.ssh/pcg-rig-audit-ed25519" "$operator@$address")
work=$(mktemp -d "$PWD/runtime/rig$rig-gta-launch.XXXXXXXX")
seed=$(PCG_RIG3_STEAM_EGRESS=1 bash scripts/build-browser-seed.sh "--webrtc-rig$rig-internet" \
    "$session" https://paul-ioan-somesan-rig-ai-2.tailc9a2e1.ts.net 'NVIDIA GeForce RTX 5080')
cp -- "$seed" "$work/browser.iso"
printf '%s\n' "$session" >"$work/stream-session"
printf '%s %s\n' "$appid" "$build" >"$work/game-build"
python3 scripts/render-rig3-steam-egress.py >"$work/steam-egress.json"
install -d "$work/scripts"
cp scripts/{verify-remote-pci.sh,rig3-ice-tap-policy.sh,rig3-steam-egress.sh} stream_relay.py "$work/"
cp scripts/{create-game-overlay.sh,guest_exec.py,browser_probe.py} "$work/scripts/"
stage=$("${remote[@]}" "bash -s -- '$template'" <<'REMOTE'
set -euo pipefail
umask 077
[[ -f $1/golden.qcow2 && ! -L $1/golden.qcow2 && $(stat -c '%a' "$1/golden.qcow2") == 444 ]]
[[ -d $1/python-deps && ! -L $1/python-deps ]]
stage=$(mktemp -d "$HOME/pcg-golden-staging.XXXXXXXX")
install -d -m 0700 "/run/user/$(id -u)/pcg-browser"
ln "$1/golden.qcow2" "$stage/golden.qcow2"
cp -al "$1/python-deps" "$stage/python-deps"
printf '%s\n' "$stage"
REMOTE
)
[[ $stage =~ ^/home/$operator/pcg-golden-staging\.[a-zA-Z0-9]{8}$ ]]
printf '%s\n' "$stage" >"$work/remote-stage"
tar -C "$work" -cf - browser.iso stream-session game-build steam-egress.json \
    verify-remote-pci.sh rig3-ice-tap-policy.sh rig3-steam-egress.sh stream_relay.py scripts |
    "${remote[@]}" "tar -xf - -C '$stage'"
printf '%s\n' "$work"
