#!/usr/bin/env python3
"""Print the isolated Rig 3 Steam egress pilot, with no host mutations."""
import argparse
import json

TAP = "pcgsteam3"
UPLINK = "eno2"
GUEST = "172.31.248.2"
TABLE = "pcg_steam3_egress"
RESOLVERS = ("1.1.1.1", "9.9.9.9")
BLOCKED = (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
    "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24", "192.168.0.0/16",
    "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/3",
    "86.125.131.3", "86.124.100.90", "31.97.46.227",
)


def policy(uplink=UPLINK):
    # The earlier nft hook rejects every packet outside the fixed guest egress policy.
    # The two compatibility rules only bypass Docker's default FORWARD DROP.
    forward = ["-i", TAP, "-o", uplink, "-s", GUEST, "-m", "conntrack",
               "--ctdir", "ORIGINAL", "--ctstate", "NEW,ESTABLISHED"]
    reply = ["-i", uplink, "-o", TAP, "-d", GUEST, "-m", "conntrack",
             "--ctdir", "REPLY", "--ctstate", "ESTABLISHED"]
    comment = ["-m", "comment", "--comment", "pcg-steam3-egress", "-j", "ACCEPT"]
    nft = f"""table inet {TABLE} {{
    set denied_ipv4 {{
        type ipv4_addr
        flags interval
        elements = {{ {", ".join(BLOCKED)} }}
    }}
    chain host_guard {{
        type filter hook input priority filter - 15; policy accept;
        iifname "{TAP}" counter drop
    }}
    chain forward_guard {{
        type filter hook forward priority filter - 15; policy accept;
        iifname "{TAP}" ip daddr @denied_ipv4 counter drop
        iifname "{TAP}" oifname "{uplink}" ip saddr {GUEST} ct direction original ct state {{ new, established }} tcp dport {{ 80, 443, 27015-27050 }} counter accept
        iifname "{TAP}" oifname "{uplink}" ip saddr {GUEST} ct direction original ct state {{ new, established }} udp dport 27015-27050 counter accept
        iifname "{TAP}" oifname "{uplink}" ip saddr {GUEST} ip daddr {{ {", ".join(RESOLVERS)} }} ct direction original ct state {{ new, established }} meta l4proto {{ udp, tcp }} th dport 53 counter accept
        iifname "{uplink}" oifname "{TAP}" ip daddr {GUEST} ct direction reply ct state established ct status snat counter accept
        iifname "{TAP}" counter drop
        oifname "{TAP}" counter drop
    }}
    chain egress_nat {{
        type nat hook postrouting priority srcnat - 5; policy accept;
        iifname "{TAP}" oifname "{uplink}" ip saddr {GUEST} counter masquerade
    }}
}}
"""
    return {
        "guest": {"egress": f"{GUEST}/30", "default_gateway": "172.31.248.1",
                  "resolvers": RESOLVERS, "ipv6": False,
                  "media_policy_route": "from 172.29.253.2/32 lookup 520 via 172.29.253.1"},
        "nftables": nft,
        "iptables_add": [["iptables", "-w", "-I", "DOCKER-USER", "1", *rule, *comment]
                         for rule in (forward, reply)],
        "iptables_check": [["iptables", "-w", "-C", "DOCKER-USER", *rule, *comment]
                           for rule in (reply, forward)],
        "iptables_delete": [["iptables", "-w", "-D", "DOCKER-USER", *rule, *comment]
                            for rule in (reply, forward)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--uplink", choices=("eno1", "eno2", "enp5s0"), default=UPLINK)
    print(json.dumps(policy(parser.parse_args().uplink), indent=2))
