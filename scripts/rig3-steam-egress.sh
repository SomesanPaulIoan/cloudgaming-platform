#!/bin/bash
# Temporary per-VM egress. The caller holds the Rig 3 diagnostic lock.
pcg_steam_rule() {
    python3 - "$pcg_steam_manifest" "$1" "$2" <<'PYRULE'
import json,subprocess,sys
path,key,index=sys.argv[1:]
subprocess.run(json.load(open(path))[key][int(index)],check=True)
PYRULE
}
pcg_steam_prepare() {
    pcg_steam_manifest=$1
    pcg_steam_policy=$2
    if ip link show pcgsteam3 >/dev/null 2>&1 ||
        nft list table inet pcg_steam3_egress >/dev/null 2>&1; then return 1; fi
    local uplink=eno2
    if [[ $(hostname -s) == paul-ioan-somesan-rig-ai-1 ]]; then uplink=enp5s0; fi
    if [[ $(hostname -s) == paul-ioan-somesan-rig-ai-2 ]]; then uplink=eno1; fi
    ip -4 route get 1.1.1.1 | grep -q "dev $uplink "
    ip -j -4 route show table all | python3 -c '
import ipaddress,json,sys
network=ipaddress.ip_network("172.31.248.0/30")
if any(network.overlaps(ipaddress.ip_network(r["dst"]))
       for r in json.load(sys.stdin) if r.get("dst") not in (None,"default")):
    raise SystemExit("Steam egress subnet already routed")
'
    python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["nftables"])' "$pcg_steam_manifest" >"$pcg_steam_policy"
    nft -c -f "$pcg_steam_policy"
    if pcg_steam_rule iptables_check 0 2>/dev/null ||
       pcg_steam_rule iptables_check 1 2>/dev/null; then return 1; fi
}
pcg_steam_start() {
    pcg_steam_owned=1
    nft -f "$pcg_steam_policy"
    pcg_steam_rule iptables_add 0
    pcg_steam_rule iptables_add 1
    ip tuntap add dev pcgsteam3 mode tap user "$1"
    ip address add 172.31.248.1/30 dev pcgsteam3
    ip link set pcgsteam3 up
    [[ ! -L /sys/class/net/pcgsteam3/master ]]
}
pcg_steam_cleanup() {
    local status=0
    if ip link show pcgsteam3 >/dev/null 2>&1; then
        ip tuntap del dev pcgsteam3 mode tap || status=1
    fi
    # A partial launch may have installed only one of these exact rules.
    for index in 0 1; do
        if pcg_steam_rule iptables_check "$index" 2>/dev/null; then
            pcg_steam_rule iptables_delete "$index" || status=1
        fi
    done
    if nft list table inet pcg_steam3_egress >/dev/null 2>&1; then
        nft delete table inet pcg_steam3_egress || status=1
    fi
    return "$status"
}
