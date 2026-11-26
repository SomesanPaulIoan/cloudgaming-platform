"""Open one temporary UDP destination for the isolated Windows WAN probe."""
import argparse
from contextlib import contextmanager
from ipaddress import IPv4Address
import json
from pathlib import Path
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


@contextmanager
def permit(namespace, port, peer=PEER, seconds=90):
    session = UUID(namespace.removeprefix("pcg-staging-"))
    if namespace != "pcg-staging-" + str(session) or not 1024 <= port <= 65535:
        raise ValueError("Invalid Windows QA peer endpoint")
    address = IPv4Address(peer)
    if not address.is_global or address.is_multicast or port < 32768 or not 90 <= seconds <= 600:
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
    args = parser.parse_args()
    with permit(args.namespace, args.port, args.peer, args.seconds):
        print("Scoped UDP peer allowance active", flush=True)
        time.sleep(args.seconds)


def interrupted(_sig, _frame):
    raise SystemExit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    main()
