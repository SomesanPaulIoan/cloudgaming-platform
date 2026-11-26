"""Open one temporary UDP destination for the isolated Windows WAN probe."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import signal
import subprocess
import time
from uuid import UUID

PEER = "31.97.46.227"
SOURCE = "172.31.254.242"
COMMENT = "pcg-windows-qa-browser-peer"


def nft(*args):
    return subprocess.run(["nft", *args], check=True, capture_output=True, text=True, timeout=6).stdout


@contextmanager
def permit(namespace, port):
    session = UUID(namespace.removeprefix("pcg-staging-"))
    if namespace != "pcg-staging-" + str(session) or not 1024 <= port <= 65535:
        raise ValueError("Invalid Windows QA peer endpoint")
    host_link = "pg" + session.hex[:12]
    if (Path("/sys/class/net") / host_link / "ifalias").read_text().strip() != "pcg-staging:" + str(session):
        raise RuntimeError("The egress network has a different owner")
    addresses = subprocess.check_output(["ip", "-j", "-n", namespace, "-4", "address", "show", "dev", "uplink0"],
                                        text=True, timeout=5)
    if not any(a.get("local") == SOURCE and a.get("prefixlen") == 30
               for link in json.loads(addresses) for a in link["addr_info"]):
        raise RuntimeError("This is not the isolated Windows pilot network")
    table = "pcg_" + session.hex

    def rules():
        return [o["rule"] for o in json.loads(nft("-j", "-a", "list", "chain", "inet", table, "forward"))["nftables"]
                if "rule" in o]

    def owned_rules():
        return [r for r in rules() if r.get("comment") == COMMENT]

    if owned_rules():
        raise RuntimeError("A previous browser allowance remains active")
    nft("insert", "rule", "inet", table, "forward",
        "iifname", host_link, "oifname", "eno1", "ip", "saddr", SOURCE,
        "ip", "daddr", PEER, "udp", "dport", str(port), "ct", "direction", "original",
        "ct", "state", "{", "new,", "established", "}", "counter", "accept",
        "comment", COMMENT)
    try:
        yield
    finally:
        # A normal VM shutdown may have removed the entire owned table.
        tables = json.loads(nft("-j", "list", "tables"))["nftables"]
        if any(o.get("table", {}).get("name") == table for o in tables):
            for row in owned_rules():
                nft("delete", "rule", "inet", table, "forward", "handle", str(row["handle"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("namespace")
    parser.add_argument("port", type=int)
    args = parser.parse_args()
    with permit(args.namespace, args.port):
        print("Scoped UDP peer allowance active", flush=True)
        time.sleep(90)


def interrupted(_sig, _frame):
    raise SystemExit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    main()
