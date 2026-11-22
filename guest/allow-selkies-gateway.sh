#!/bin/bash
# Only after the existing guest tailnet firewall and ephemeral identity are up.
set -euo pipefail
[[ $EUID == 0 && $# == 2 && $1 == --inside-disposable-guest ]]
systemd-detect-virt --quiet --vm
gateway=$2
python3 - "$gateway" <<'PY'
from ipaddress import IPv4Address, IPv4Network
import sys
if IPv4Address(sys.argv[1]) not in IPv4Network("192.0.2.25/10"):
    raise SystemExit("Expected private Tailscale gateway IPv4")
PY
iptables -C INPUT -i tailscale0 -j PCG_TAIL_INPUT
iptables -C OUTPUT -o tailscale0 -j PCG_TAIL_OUTPUT
rule=(-s "$gateway" -p tcp --dport 8080 -j RETURN)
if ! iptables -C PCG_TAIL_INPUT "${rule[@]}" 2>/dev/null; then
    iptables -I PCG_TAIL_INPUT 1 "${rule[@]}"
fi
