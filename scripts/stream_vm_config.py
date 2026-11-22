"""Generate a private streaming pilot domain and UID-scoped egress rules."""
import argparse
from pathlib import Path
from xml.etree import ElementTree as ET


def render(domain, uid, gid):
    if not 100 <= uid < 2**31 - 1 or gid <= 0:
        raise ValueError("A dedicated non-root QEMU account is required")
    tree = ET.parse(domain)
    root = tree.getroot()
    devices = root.find("devices")
    if devices is None or devices.find("interface") is not None or root.find("seclabel") is not None:
        raise ValueError("Expected the offline pilot XML")
    label = ET.SubElement(root, "seclabel", type="static", model="dac", relabel="yes")
    ET.SubElement(label, "label").text = f"+{uid}:+{gid}"
    interface = ET.SubElement(devices, "interface", type="user")
    ET.SubElement(interface, "model", type="virtio")
    return ET.tostring(root, encoding="unicode")


def nft_rules(uid):
    return f"""table inet pcgaming_stream {{
    chain scoped_output {{
        type filter hook output priority -10; policy accept;
        meta skuid {uid} meta nfproto ipv6 counter reject
        meta skuid {uid} fib daddr type local counter reject
        meta skuid {uid} ip daddr {{ 0.0.0.0/8, 10.0.0.0/8, 192.0.2.25/10,
            127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.168.0.0/16,
            198.18.0.0/15, 224.0.0.0/4, 240.0.0.0/4 }} counter reject
    }}
}}
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("domain", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("uid", type=int)
    parser.add_argument("gid", type=int)
    args = parser.parse_args()
    domain = render(args.domain, args.uid, args.gid)
    args.output.mkdir(mode=0o700)
    (args.output / "domain.xml").write_text(domain + "\n")
    (args.output / "egress.nft").write_text(nft_rules(args.uid))


if __name__ == "__main__":
    main()
