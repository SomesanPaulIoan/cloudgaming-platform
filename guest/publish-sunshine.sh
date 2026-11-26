#!/bin/bash
set -euo pipefail
[[ $EUID == 0 && $# == 1 && $1 == --inside-disposable-guest ]]
systemd-detect-virt --quiet --vm
address=$(tailscale ip -4)
python3 - "$address" <<'PY'
import ipaddress, sys
if ipaddress.IPv4Address(sys.argv[1]) not in ipaddress.IPv4Network("100.64.0.0/10"):
    raise SystemExit("Expected a Tailscale IPv4")
PY
ip -4 -o addr show dev tailscale0 | awk -v ip="$address/32" '$4==ip { ok=1 } END {exit !ok}'
command -v iptables >/dev/null
iptables -C INPUT -i tailscale0 -j PCG_TAIL_INPUT
iptables -C OUTPUT -o tailscale0 -j PCG_TAIL_OUTPUT
runuser -u gaming -- sed -i "s/^bind_address = .*/bind_address = $address/" /home/gaming/.config/sunshine/sunshine.conf
# This is a disposable guest with no paired stream at bootstrap.
runuser -u gaming -- sh -c 'grep -q "^origin_web_ui_allowed " "$1" || printf "\norigin_web_ui_allowed = wan\n" >>"$1"' sh /home/gaming/.config/sunshine/sunshine.conf
config=/home/gaming/.config/sunshine/sunshine.conf
runuser -u gaming -- sed -i '/^csrf_allowed_origins[[:space:]]*=/d' "$config"
runuser -u gaming -- sh -c 'printf "csrf_allowed_origins = https://%s:47990\n" "$1" >>"$2"' sh "$address" "$config"
systemctl restart gdm3
for _ in {1..30}; do
    if ss -H -ltn 'sport = :47990' | grep -Fq "$address:47990"; then
        printf 'GAMING_STREAM_PUBLISHED\n' >/dev/ttyS0
        break
    fi
    sleep 2
done
ss -H -ltn 'sport = :47990' | grep -Fq "$address:47990"
printf 'Guest Sunshine address %s\n' "$address"
