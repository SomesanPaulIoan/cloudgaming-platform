#!/bin/bash
# Run as guest root before opening a Sunshine listener.
set -euo pipefail
[[ $EUID == 0 && $# == 4 && $1 == --inside-disposable-guest ]]
systemd-detect-virt --quiet --vm
package=$2
digest=$3
client=$4
[[ $digest =~ ^[0-9a-f]{64}$ ]]
python3 - "$client" <<'PY'
import ipaddress, sys
address = ipaddress.IPv4Address(sys.argv[1])
if address not in ipaddress.IPv4Network("100.64.0.0/10"):
    raise SystemExit("Expected the Mac's Tailscale IPv4")
PY
[[ ! -e /var/lib/tailscale/tailscaled.state ]]
printf '%s  %s\n' "$digest" "$package" | sha256sum -c -
# dpkg install may start a daemon via its vendor unit. Install the guest override first.
install -d -m 0755 /etc/systemd/system/tailscaled.service.d
cat >/etc/systemd/system/tailscaled.service.d/90-ephemeral.conf <<'UNIT'
[Service]
ExecStart=
ExecStart=/usr/sbin/tailscaled --state=mem: --statedir=/run/tailscale --socket=/run/tailscale/tailscaled.sock
RuntimeDirectory=tailscale
UNIT
dpkg -i -- "$package"
systemctl daemon-reload
# Prevent reachability of other tailnet devices from the guest. Existing Sunshine replies
# remain allowed. Install INPUT on top so platform rules cannot broaden the client list.
iptables -N PCG_TAIL_INPUT
iptables -A PCG_TAIL_INPUT -s "$client" -p tcp -m multiport --dports 47984,47989,47990,48010 -j RETURN
iptables -A PCG_TAIL_INPUT -s "$client" -p udp -m multiport --dports 47998:48000,48002,48010 -j RETURN
iptables -A PCG_TAIL_INPUT -j DROP
iptables -I INPUT 1 -i tailscale0 -j PCG_TAIL_INPUT
iptables -N PCG_TAIL_OUTPUT
iptables -A PCG_TAIL_OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
iptables -A PCG_TAIL_OUTPUT -d "$client" -p udp -m multiport --sports 47998:48000,48002,48010 -j RETURN
iptables -A PCG_TAIL_OUTPUT -j REJECT
iptables -I OUTPUT 1 -o tailscale0 -j PCG_TAIL_OUTPUT
ip6tables -I INPUT 1 -i tailscale0 -j DROP
ip6tables -I OUTPUT 1 -o tailscale0 -j DROP
systemctl enable --now tailscaled.service
systemctl restart tailscaled.service
