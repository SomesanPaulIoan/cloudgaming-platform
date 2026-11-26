#!/bin/bash
# Sourced by the Rig 3 pilot. The caller holds the exclusive PCI pilot lock.
pcg_ice_rules() {
    pcg_ice_client=$1
    pcg_ice_uplink=tailscale0
    pcg_ice_ingress=100.123.210.104
    pcg_ice_table=pcg_ice3
    pcg_ice_port=52000
    local source_filter="ip saddr $pcg_ice_client"
    local reply_filter="ip daddr $pcg_ice_client"
    local -a client_source=(-s "$pcg_ice_client") client_destination=(-d "$pcg_ice_client")
    case ${3:-private} in
        private) [[ $pcg_ice_client == 100.106.202.56 || $pcg_ice_client == 100.103.226.64 ]] || return 1 ;;
        public)
            python3 - "$pcg_ice_client" <<'PYIP' || return 1
from ipaddress import IPv4Address
from sys import argv
address = IPv4Address(argv[1])
if not address.is_global or address.is_multicast or str(address) == "86.125.131.3":
    raise SystemExit("Expected a routable IPv4 from another location")
PYIP
            pcg_ice_uplink=eno2
            pcg_ice_ingress=192.168.1.115
            pcg_ice_table=pcg_public_ice3
            ;;
        internet)
            [[ $pcg_ice_client == internet ]] || return 1
            pcg_ice_uplink=eno2
            pcg_ice_ingress=192.168.1.115
            pcg_ice_table=pcg_public_ice3
            if [[ $(hostname -s) == paul-ioan-somesan-rig-ai-2 ]]; then
                pcg_ice_uplink=eno1
                pcg_ice_ingress=192.168.1.136
                pcg_ice_table=pcg_public_ice2
                pcg_ice_port=51000
            elif [[ $(hostname -s) == paul-ioan-somesan-rig-ai-4 ]]; then
                pcg_ice_ingress=192.168.1.137
                pcg_ice_table=pcg_public_ice4
                pcg_ice_port=50000
            fi
            if [[ $(hostname -s) == paul-ioan-somesan-rig-ai-1 ]]; then
                pcg_ice_uplink=enp5s0
                pcg_ice_ingress=192.168.1.140
                pcg_ice_table=pcg_public_ice1
                pcg_ice_port=50000
            fi
            # The network permits only responses to a flow DNATed from the uplink.
            # Exclude LAN, Tailnet, loopback, metadata and other special-source IPs.
            local special='{ 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/3 }'
            source_filter="ip saddr != $special"
            reply_filter="ip daddr != $special"
            client_source=()
            client_destination=()
            ;;
        *) return 1 ;;
    esac
    pcg_ice_forward=(-i "$pcg_ice_uplink" -o pcgice3 "${client_source[@]}" -d 172.29.253.2 -p udp --dport $pcg_ice_port -m conntrack --ctstate NEW,ESTABLISHED --ctdir ORIGINAL --ctorigdst "$pcg_ice_ingress" --ctorigdstport $pcg_ice_port -m comment --comment pcg-ice3 -j ACCEPT)
    pcg_ice_reply=(-i pcgice3 -o "$pcg_ice_uplink" -s 172.29.253.2 "${client_destination[@]}" -p udp --sport $pcg_ice_port -m conntrack --ctstate ESTABLISHED --ctdir REPLY --ctorigdst "$pcg_ice_ingress" --ctorigdstport $pcg_ice_port -m comment --comment pcg-ice3 -j ACCEPT)
    cat >"$2" <<EOF
table inet $pcg_ice_table {
    chain ingress_nat {
        type nat hook prerouting priority dstnat - 5; policy accept;
        iifname "$pcg_ice_uplink"  $source_filter ip daddr $pcg_ice_ingress udp dport $pcg_ice_port counter dnat ip to 172.29.253.2:$pcg_ice_port
    }
    chain host_guard {
        type filter hook input priority filter - 15; policy accept;
        iifname "pcgice3" counter drop
    }
    chain forward_guard {
        type filter hook forward priority filter - 15; policy accept;
        iifname "$pcg_ice_uplink" oifname "pcgice3"  $source_filter ip daddr 172.29.253.2 udp dport $pcg_ice_port ct state { new, established } ct status dnat counter accept
        iifname "pcgice3" oifname "$pcg_ice_uplink" ip saddr 172.29.253.2 $reply_filter udp sport $pcg_ice_port ct state established ct status dnat counter accept
        iifname "pcgice3" counter drop
        oifname "pcgice3" counter drop
    }
}
EOF
}

pcg_ice_preflight() {
    [[ $(iptables -V) == *nf_tables* ]]
    iptables -C FORWARD -j DOCKER-USER
    [[ $(sysctl -n net.ipv4.ip_forward) == 1 ]]
    if nft list table inet "$pcg_ice_table" >/dev/null 2>&1; then return 1; fi
    if ip link show dev pcgice3 >/dev/null 2>&1; then return 1; fi
    [[ -z $(ss -Hlun "sport = :$pcg_ice_port") ]]
    local route_probe=$pcg_ice_client
    if [[ $route_probe == internet ]]; then route_probe=86.124.100.90; fi
    [[ $(ip -4 route get "$route_probe") == *"dev $pcg_ice_uplink "* ]]
    python3 - <<'PY'
import ipaddress, json, subprocess
subnet = ipaddress.ip_network("172.29.253.0/30")
routes = json.loads(subprocess.check_output(["ip", "-j", "-4", "route", "show", "table", "all"]))
for route in routes:
    dst = route.get("dst", "default")
    if dst != "default" and subnet.overlaps(ipaddress.ip_network(dst, strict=False)):
        raise SystemExit(f"Route overlaps diagnostic subnet: {dst}")
ids = subprocess.check_output(["docker", "network", "ls", "-q"], text=True).split()
for network in json.loads(subprocess.check_output(["docker", "network", "inspect", *ids])):
    for config in network.get("IPAM", {}).get("Config") or []:
        existing = ipaddress.ip_network(config["Subnet"])
        if existing.version == 4 and subnet.overlaps(existing):
            raise SystemExit(f"Docker subnet overlaps diagnostic subnet: {existing}")
PY
    systemctl is-active --quiet ssh
    systemctl is-active --quiet tailscaled
    nft -c -f "$1"
    if iptables -w -C DOCKER-USER "${pcg_ice_forward[@]}" 2>/dev/null; then return 1; fi
    if iptables -w -C DOCKER-USER "${pcg_ice_reply[@]}" 2>/dev/null; then return 1; fi
}

pcg_ice_apply() {
    pcg_ice_owned=1
    nft -f "$1"
    iptables -w -I DOCKER-USER 1 "${pcg_ice_forward[@]}"
    iptables -w -I DOCKER-USER 1 "${pcg_ice_reply[@]}"
    ip tuntap add dev pcgice3 mode tap user "$2"
    ip address add 172.29.253.1/30 dev pcgice3
    ip link set pcgice3 up
    [[ ! -L /sys/class/net/pcgice3/master ]]
}

pcg_ice_revoke() {
    local result=0
    if ip link show dev pcgice3 >/dev/null 2>&1; then
        ip link set pcgice3 down || result=1
    fi
    if iptables -w -C DOCKER-USER "${pcg_ice_reply[@]}" 2>/dev/null; then
        iptables -w -D DOCKER-USER "${pcg_ice_reply[@]}" || result=1
    fi
    if iptables -w -C DOCKER-USER "${pcg_ice_forward[@]}" 2>/dev/null; then
        iptables -w -D DOCKER-USER "${pcg_ice_forward[@]}" || result=1
    fi
    return "$result"
}

pcg_ice_remove() {
    local result=0
    pcg_ice_revoke || result=1
    if ip link show dev pcgice3 >/dev/null 2>&1; then
        ip tuntap del dev pcgice3 mode tap || result=1
    fi
    if nft list table inet "$pcg_ice_table" >/dev/null 2>&1; then
        nft delete table inet "$pcg_ice_table" || result=1
    fi
    return "$result"
}
