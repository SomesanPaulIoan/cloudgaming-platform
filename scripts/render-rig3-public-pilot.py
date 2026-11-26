#!/usr/bin/env python3
"""Render, without applying, the scoped public IPv4 Rig 3 pilot policy."""
import argparse
from ipaddress import IPv4Address
import json

WAN = "86.125.131.3"
LAN = "192.168.1.115"
GUEST = "172.29.253.2"
UPLINK = "eno2"
TAP = "pcgice3"
PORT = "52000"


def external_peer(value):
    try:
        address = IPv4Address(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Expected an IPv4 address") from error
    if not address.is_global or address.is_multicast or str(address) == WAN:
        raise argparse.ArgumentTypeError("Expected a routable external IPv4 distinct from Rig 3 WAN")
    return str(address)


def policy(client):
    original = ["-i", UPLINK, "-o", TAP, "-s", client, "-d", GUEST,
                "-p", "udp", "--dport", PORT, "-m", "conntrack", "--ctstate",
                "NEW,ESTABLISHED", "--ctdir", "ORIGINAL"]
    reply = ["-i", TAP, "-o", UPLINK, "-s", GUEST, "-d", client,
             "-p", "udp", "--sport", PORT, "-m", "conntrack", "--ctstate",
             "ESTABLISHED", "--ctdir", "REPLY"]
    scope = ["--ctorigdst", LAN, "--ctorigdstport", PORT,
             "-m", "comment", "--comment", "pcg-public-ice3", "-j", "ACCEPT"]
    nft = f"""table inet pcg_public_ice3 {{
    chain inbound {{
        type nat hook prerouting priority dstnat - 5; policy accept;
        iifname "{UPLINK}" ip saddr {client} ip daddr {LAN} udp dport {PORT} counter dnat ip to {GUEST}:{PORT}
    }}
    chain host_guard {{
        type filter hook input priority filter - 15; policy accept;
        iifname "{TAP}" counter drop
    }}
    chain forward_guard {{
        type filter hook forward priority filter - 15; policy accept;
        iifname "{UPLINK}" oifname "{TAP}" ip saddr {client} ip daddr {GUEST} udp dport {PORT} ct state {{ new, established }} ct status dnat counter accept
        iifname "{TAP}" oifname "{UPLINK}" ip saddr {GUEST} ip daddr {client} udp sport {PORT} ct state established ct status dnat counter accept
        iifname "{TAP}" counter drop
        oifname "{TAP}" counter drop
    }}
}}
"""
    return {
        "router_mapping": {"protocol": "udp", "external": f"{WAN}:{PORT}",
                           "internal": f"{LAN}:{PORT}", "source_ipv4": client},
        "guest_media": {"address": f"{GUEST}/30", "route": f"{client}/32 via 172.29.253.1",
                        "default_route": False, "ice_advertised": f"{WAN}:{PORT}"},
        "nftables": nft,
        "iptables_add": [["iptables", "-w", "-I", "DOCKER-USER", "1", *rule, *scope]
                         for rule in (original, reply)],
        "iptables_delete": [["iptables", "-w", "-D", "DOCKER-USER", *rule, *scope]
                            for rule in (reply, original)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-ip", required=True, type=external_peer)
    args = parser.parse_args()
    print(json.dumps(policy(args.client_ip), indent=2))
