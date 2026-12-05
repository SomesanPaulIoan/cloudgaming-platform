#!/bin/bash
set -euo pipefail

allow_file=${1:-/etc/cloudgaming-turn/allowed-peers}
[[ -f $allow_file && ! -L $allow_file && $(stat -c '%u:%a' "$allow_file") == 0:644 ]]

mapfile -t peers < <(sed -n '/^[0-9][0-9.]*$/p' "$allow_file")
(( ${#peers[@]} >= 1 && ${#peers[@]} <= 16 ))
peer_set=$(IFS=,; printf '%s' "${peers[*]}")

if nft list table inet pcg_gta_pilot_turn >/dev/null 2>&1; then
    nft delete table inet pcg_gta_pilot_turn
fi
if nft list table inet cloudgaming_turn_guard >/dev/null 2>&1; then
    nft delete table inet cloudgaming_turn_guard
fi

nft -f - <<EOF
table inet cloudgaming_turn_guard {
    set allowed_peers {
        type ipv4_addr
        elements = { $peer_set }
    }
    chain input {
        type filter hook input priority -10; policy accept;
        ip daddr 31.97.46.227 udp dport 27050 counter accept comment "CloudGaming TURN client"
        ip daddr 31.97.46.227 tcp dport 27050 counter accept comment "CloudGaming TURN TCP client"
        ip daddr 31.97.46.227 ip saddr @allowed_peers udp dport 49200-49219 counter accept comment "CloudGaming TURN relay"
        ip daddr 31.97.46.227 udp dport 49200-49219 counter drop comment "CloudGaming non-rig relay"
    }
}
EOF
