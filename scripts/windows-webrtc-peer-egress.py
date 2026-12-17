"""Open one temporary UDP destination for the isolated Windows WAN probe."""
import argparse
from contextlib import contextmanager
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re
import signal
import subprocess
import time
from uuid import UUID

PEER = "31.97.46.227"
SOURCE = "172.31.254.242"
COMMENT = "pcg-windows-qa-browser-peer"
REPLY_GUARD = "pcg-windows-qa-media-reply-guard"
MEDIA_MARK = "0xc61001"


def nft(*args):
    return subprocess.run(["nft", *args], check=True, capture_output=True, text=True, timeout=6).stdout


def verify_lan_peer(address, expected_mac):
    private_networks = (IPv4Network("10.0.0.0/8"), IPv4Network("172.16.0.0/12"), IPv4Network("192.168.0.0/16"))
    if not expected_mac or not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", expected_mac):
        raise ValueError("LAN QA requires the independently verified receiver MAC")
    route = json.loads(subprocess.check_output(["ip", "-j", "-4", "route", "get", str(address)],
                                               text=True, timeout=5))[0]
    if (not any(address in network for network in private_networks) or route.get("dev") != "eno1" or
            "gateway" in route or route.get("type", "unicast") != "unicast"):
        raise ValueError("LAN QA requires an on-link private IPv4 peer on eno1")
    neighbors = json.loads(subprocess.check_output(["ip", "-j", "-4", "neigh", "show", "to", str(address),
                                                     "dev", "eno1"], text=True, timeout=5))
    if not any(row.get("lladdr") == expected_mac and "REACHABLE" in row.get("state", []) for row in neighbors):
        raise ValueError("LAN receiver identity is not verified in the current neighbor table")


@contextmanager
def permit(namespace, port, peer=PEER, seconds=90, lan=False, lan_mac=None):
    session = UUID(namespace.removeprefix("pcg-staging-"))
    if namespace != "pcg-staging-" + str(session) or not 1024 <= port <= 65535:
        raise ValueError("Invalid Windows QA peer endpoint")
    address = IPv4Address(peer)
    if port < 32768 or not 90 <= seconds <= (1080 if lan else 750) or address.is_multicast:
        raise ValueError("Invalid UDP peer or allowance duration")
    if lan:
        verify_lan_peer(address, lan_mac)
    elif not address.is_global:
        raise ValueError("The peer must be a public IPv4 unicast address")
    host_link = "pg" + session.hex[:12]
    if (Path("/sys/class/net") / host_link / "ifalias").read_text().strip() != "pcg-staging:" + str(session):
        raise RuntimeError("The egress network has a different owner")
    addresses = subprocess.check_output(["ip", "-j", "-n", namespace, "-4", "address", "show", "dev", "uplink0"],
                                        text=True, timeout=5)
    if not any(a.get("local") == SOURCE and a.get("prefixlen") == 30
               for link in json.loads(addresses) for a in link["addr_info"]):
        raise RuntimeError("This is not the isolated Windows pilot network")
    table = "pcg_" + session.hex
    endpoint_set = "windows_qa_peer"

    def rules():
        return [o["rule"] for o in json.loads(nft("-j", "-a", "list", "chain", "inet", table, "forward"))["nftables"]
                if "rule" in o]

    def owned_rules():
        return [r for r in rules() if r.get("comment") == COMMENT]

    if owned_rules():
        raise RuntimeError("A previous browser allowance remains active")
    # Put the address and port in one expiring kernel element. An abandoned
    # process cannot leave a usable rule after the time limit.
    insertion = ""
    if not any(row.get("comment") == REPLY_GUARD for row in rules()):
        insertion = (
            f'insert rule inet {table} forward iifname "eno1" oifname "{host_link}" '
            f'ip daddr {SOURCE} ct direction reply ct mark {MEDIA_MARK} counter drop '
            f'comment "{REPLY_GUARD}"\n'
        )
    transaction = insertion + (
        f'add set inet {table} {endpoint_set} {{ type ipv4_addr . inet_service; flags timeout; }}\n'
        f'add element inet {table} {endpoint_set} {{ {address} . {port} timeout {seconds}s }}\n'
        f'insert rule inet {table} forward iifname "{host_link}" oifname "eno1" '
        f'ip saddr {SOURCE} ip daddr . udp dport @{endpoint_set} '
        f'ct direction original ct state {{ new, established }} ct mark set {MEDIA_MARK} '
        f'counter accept comment "{COMMENT}"\n'
        f'insert rule inet {table} forward iifname "eno1" oifname "{host_link}" '
        f'ip daddr {SOURCE} ip saddr . udp sport @{endpoint_set} ct direction reply '
        f'ct state established ct mark {MEDIA_MARK} counter accept comment "{COMMENT}"\n'
    )
    subprocess.run(["nft", "-f", "-"], input=transaction, text=True,
                   check=True, capture_output=True, timeout=6)
    try:
        yield
    finally:
        tables = json.loads(nft("-j", "list", "tables"))["nftables"]
        if any(o.get("table", {}).get("name") == table for o in tables):
            for row in owned_rules():
                nft("delete", "rule", "inet", table, "forward", "handle", str(row["handle"]))
            nft("delete", "set", "inet", table, endpoint_set)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("namespace")
    parser.add_argument("port", type=int)
    parser.add_argument("--peer", default=PEER, help="Public IPv4 verified by the operator")
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--lan", action="store_true", help="Permit only this on-link LAN QA endpoint")
    parser.add_argument("--lan-mac", help="Receiver MAC read independently from its active interface")
    args = parser.parse_args()
    with permit(args.namespace, args.port, args.peer, args.seconds, lan=args.lan, lan_mac=args.lan_mac):
        print("Scoped UDP peer allowance active", flush=True)
        time.sleep(args.seconds)


def interrupted(_sig, _frame):
    raise SystemExit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    main()
