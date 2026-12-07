#!/bin/bash
set -euo pipefail

readonly TABLE="pcg_gta_pilot_stun"
readonly SET="qa_direct_client"
readonly ALLOW_FILE="/etc/cloudgaming-stun/allowed-clients"

[[ $EUID -eq 0 ]] || { echo "Run as root" >&2; exit 1; }
[[ -f $ALLOW_FILE && ! -L $ALLOW_FILE ]]
[[ $(stat -c '%u:%a' "$ALLOW_FILE") == 0:644 ]]

mapfile -t clients < <(sed -n '/^[0-9][0-9.]*$/p' "$ALLOW_FILE")
(( ${#clients[@]} >= 1 && ${#clients[@]} <= 16 ))

for client in "${clients[@]}"; do
    python3 - "$client" <<'PY'
import ipaddress
import sys

address = ipaddress.ip_address(sys.argv[1])
if not isinstance(address, ipaddress.IPv4Address) or not address.is_global:
    raise SystemExit("Expected a globally routable IPv4 address")
PY
done

if ! nft list table inet "$TABLE" >/dev/null 2>&1; then
    nft -f - <<EOF
table inet $TABLE {
    set $SET {
        type ipv4_addr
        flags timeout
    }
    chain input {
        type filter hook input priority -15; policy accept;
        ip daddr 31.97.46.227 ip saddr @$SET udp dport 27049 \
            counter accept comment "pcg-qa-direct-stun"
        ip daddr 31.97.46.227 udp dport 27049 \
            counter drop comment "pcg-qa-direct-stun-non-allowlisted"
    }
}
EOF
fi

{
    printf 'flush set inet %s %s\n' "$TABLE" "$SET"
    for client in "${clients[@]}"; do
        printf 'add element inet %s %s { %s }\n' "$TABLE" "$SET" "$client"
    done
} | nft -f -
