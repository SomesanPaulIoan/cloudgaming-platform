#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
ns=$(sudo -n ip netns identify "$(sudo -n fuser /dev/vfio/49 2>/dev/null | awk '{print $1}')")
[[ "$ns" =~ ^pcg-staging-[a-f0-9-]{36}$ ]]
peer=$(cat runtime/windows-installer/webrtc-external-dir)
[[ "$peer" =~ ^/var/tmp/pcg-windows-qa\.[A-Za-z0-9]{8}$ ]]
mode=${1:-webrtc}
[[ "$mode" = webrtc || "$mode" = wgc || "$mode" = d3d || "$mode" = gta || "$mode" = gta-default ]]
work=$(mktemp -d "$PWD/runtime/windows-installer/wan.XXXXXXXX")
ticket="$work/ticket"
portfile="$work/peer"
suffix=$(date +%s)
site="pcg-v2-wa-broker-$suffix"
remote="pcg-v2-wa-peer-$suffix"
acl="pcg-v2-wa-egress-$suffix"
container="pcg-windows-wan-proof-$suffix"
ssh=(ssh -i "$HOME/.ssh/pcg-hostinger-edge-ed25519" -o BatchMode=yes -o ConnectTimeout=6 root@31.97.46.227)
for asset in windows-webrtc-probe.py windows-webrtc-browser.cjs; do
  "${ssh[@]}" "cat > '$peer/$asset'; chown 65534:65534 '$peer/$asset'" < "scripts/$asset"
done
trap 'sudo -n systemctl stop "$acl" "$site" 2>/dev/null || true; "${ssh[@]}" "systemctl stop $remote; docker container stop -t 3 $container" 2>/dev/null || true' EXIT
sudo -n systemd-run --quiet --unit="$site" --property=RuntimeMaxSec=4min /usr/sbin/ip netns exec "$ns" /usr/bin/setpriv --reuid "$(id -u)" --regid "$(id -g)" --clear-groups /usr/bin/python3 -B "$PWD/scripts/windows-webrtc-probe.py" "$ticket" --hostinger-peer-port "$portfile"
"${ssh[@]}" "systemd-run --quiet --unit=$remote --property=RuntimeMaxSec=4min --property=User=nobody /usr/bin/python3 -B '$peer/windows-webrtc-probe.py' '$peer/ticket-$suffix'"
for i in $(seq 1 10); do [ ! -s "$ticket" ] || break; sleep 1; done
test -s "$ticket"
"${ssh[@]}" "for i in \$(seq 1 10); do test ! -s '$peer/ticket-$suffix' || break; sleep 1; done; test -s '$peer/ticket-$suffix'"
"${ssh[@]}" "docker run --rm --name $container --network host --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges --read-only --tmpfs /tmp:rw,nosuid,size=256m --shm-size=128m --memory=768m --cpus=0.50 -e HOME=/tmp -e PCG_QA_WGC=$([ "$mode" = wgc ] && echo 1 || echo 0) -e PCG_QA_CHROME=/probe/chrome/chrome --mount type=bind,source='$peer',target=/probe,readonly mcr.microsoft.com/playwright@sha256:f1e7e01021efd65dd1a2c56064be399f3e4de00fd021ac561325f2bfbb2b837a node /probe/windows-webrtc-browser.cjs /probe/ticket-$suffix" >"$work/browser.log" 2>&1 &
browser=$!
python3 scripts/windows-seat-probe.py "$mode" --ticket "$ticket" >"$work/sender.log" 2>&1 &
sender=$!
local_signal() {
  sudo -n ip netns exec "$ns" /usr/bin/setpriv --reuid "$(id -u)" --regid "$(id -g)" --clear-groups \
    /bin/bash -c '
      ticket=$(cat "$1")
      case "$2" in
        offer) exec curl -fSs --max-time 60 "http://127.0.0.1:18751/$ticket/offer" ;;
        answer) exec curl -fSs --max-time 8 -H "Content-Type: application/sdp" --data-binary @- \
                  "http://127.0.0.1:18751/$ticket/answer" ;;
      esac
    ' signal "$ticket" "$1"
}
local_signal offer |
  "${ssh[@]}" "cap=\$(cat '$peer/ticket-$suffix'); curl -fSs --max-time 25 -H 'Content-Type: application/sdp' --data-binary @- http://127.0.0.1:18751/\$cap/whip" |
  local_signal answer
port=$(cat "$portfile")
[[ "$port" =~ ^[0-9]{4,5}$ ]]
sudo -n systemd-run --quiet --unit="$acl" --property=RuntimeMaxSec=100s /usr/bin/python3 -B "$PWD/scripts/windows-webrtc-peer-egress.py" "$ns" "$port"
rc=0
wait "$browser" || rc=$?
sed -E 's@/[A-Za-z0-9_-]{32}/@/[probe]/@g' "$work/browser.log"
if ((rc)); then sudo -n journalctl -u "$acl" -n 6 -o cat --no-pager; fi
wait "$sender" || true
head -5 "$work/sender.log"
exit "$rc"
