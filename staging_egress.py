"""Render per-session IPv4 egress rules for a disposable QA namespace."""
from contextlib import contextmanager
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re
import shlex
import subprocess
from uuid import UUID

from staging_topology import QA_STREAM_TARGETS, RIG_SLOTS, session_media_port


DENIED = (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
    "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24",
    "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
    "224.0.0.0/3",
)


QA_PORTS_BY_INGRESS = {
    address: frozenset(session_media_port(rig, bdf[5:7]) for bdf in RIG_SLOTS[rig])
    for rig, (_, address, _) in QA_STREAM_TARGETS.items()
}
WINDOWS_TCP_PORTS = "80, 443, 1119, 3724, 6113, 27015-27050"


@dataclass(frozen=True)
class QaUdpIngress:
    """One operator-selected public client, host interface address and UDP port."""

    client: IPv4Address
    ingress: IPv4Address
    port: int

    def __post_init__(self):
        if (not isinstance(self.client, IPv4Address) or not self.client.is_global
                or self.client.is_multicast
                or not isinstance(self.ingress, IPv4Address) or self.ingress.is_loopback
                or self.ingress.is_multicast or self.ingress.is_unspecified
                or type(self.port) is not int
                or not (self.port in QA_PORTS_BY_INGRESS.get(str(self.ingress), ())
                        or (str(self.ingress) == "192.168.1.137" and 50000 <= self.port <= 50004))):
            raise ValueError("Expected one approved QA UDP endpoint")


@dataclass(frozen=True)
class SteamEgress:
    session: UUID
    network: IPv4Network
    uplink: str
    administrative_addresses: tuple[IPv4Address, ...]
    media: QaUdpIngress | None = None
    windows_media: bool = False
    windows_media_port: int | None = None
    windows_media_ingress: IPv4Address | None = None

    def __post_init__(self):
        if not isinstance(self.session, UUID):
            raise ValueError("Expected a session UUID")
        if (not isinstance(self.network, IPv4Network) or self.network.prefixlen != 30
                or not self.network.subnet_of(IPv4Network("172.31.0.0/16"))):
            raise ValueError("Expected a dedicated staging /30")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}", self.uplink):
            raise ValueError("Invalid uplink")
        if not self.administrative_addresses or any(
            not isinstance(address, IPv4Address) for address in self.administrative_addresses
        ):
            raise ValueError("Supply the host and control plane administrative IP addresses")
        if self.media is not None and (
            not isinstance(self.media, QaUdpIngress) or self.media.ingress == self.source
            or (self.media.client in self.administrative_addresses and not (
                (str(self.media.client) == "86.125.131.3" and 50000 <= self.media.port <= 50999)
                or (str(self.media.client), str(self.media.ingress), self.media.port) in {
                    ("86.124.100.90", "192.168.1.136", 51000),
                    ("86.124.100.90", "192.168.1.115", 52000),
                }))
            or self.media.client == self.media.ingress
        ):
            raise ValueError("Invalid QA media endpoint for this session")
        if self.uplink == self.host_link:
            raise ValueError("The staging link cannot be its own uplink")
        if type(self.windows_media) is not bool or (self.windows_media and self.media is not None):
            raise ValueError("Windows leases use dynamic media authorization")
        if self.windows_media and (
                type(self.windows_media_port) is not int
                or not 1024 <= self.windows_media_port <= 65535
                or not isinstance(self.windows_media_ingress, IPv4Address)
                or not self.windows_media_ingress.is_private):
            raise ValueError("Windows leases require their reviewed public media ingress")
        if not self.windows_media and (
                self.windows_media_port is not None or self.windows_media_ingress is not None):
            raise ValueError("Windows media ingress requires a Windows lease")

    @property
    def table(self):
        return "pcg_" + self.session.hex

    @property
    def host_link(self):
        return "pg" + self.session.hex[:12]

    @property
    def source(self):
        return self.network.network_address + 2

    @property
    def namespace(self):
        return "pcg-staging-" + str(self.session)

    @property
    def owner(self):
        return f"pcg-staging:{self.session}"

    def docker_rules(self):
        link, wan, source = self.host_link, self.uplink, str(self.source)
        tag = ("-m", "comment", "--comment", self.owner, "-j", "ACCEPT")
        rules = (
            ("-i", link, "-o", wan, "-s", source, "-m", "conntrack",
             "--ctdir", "ORIGINAL", "--ctstate", "NEW,ESTABLISHED", *tag),
            ("-i", wan, "-o", link, "-d", source, "-m", "conntrack",
             "--ctdir", "REPLY", "--ctstate", "ESTABLISHED", *tag),
        )
        if self.media:
            port, client, ingress = str(self.media.port), str(self.media.client), str(self.media.ingress)
            original = ("--ctorigdst", ingress, "--ctorigdstport", port)
            rules += (
                ("-i", wan, "-o", link, "-s", client, "-d", source, "-p", "udp", "--dport", port,
                 "-m", "conntrack", "--ctdir", "ORIGINAL", "--ctstate", "NEW,ESTABLISHED", *original, *tag),
                ("-i", link, "-o", wan, "-s", source, "-d", client, "-p", "udp", "--sport", port,
                 "-m", "conntrack", "--ctdir", "REPLY", "--ctstate", "ESTABLISHED", *original, *tag),
            )
        return rules

    def docker_enabled(self, run):
        result = run(("iptables", "-w", "5", "-S", "FORWARD"), check=True,
                     timeout=10, capture_output=True, text=True)
        return "-A FORWARD -j DOCKER-USER" in result.stdout.splitlines()

    def docker_remove(self, run, *, recovering=False):
        ruleset = run(("iptables", "-w", "5", "-S"), check=True, timeout=10,
                      capture_output=True, text=True)
        if "-N DOCKER-USER" not in ruleset.stdout.splitlines():
            return
        if not recovering:
            for rule in reversed(self.docker_rules()):
                match = run(("iptables", "-w", "5", "-C", "DOCKER-USER", *rule),
                            timeout=10, capture_output=True)
                if match.returncode == 0:
                    run(("iptables", "-w", "5", "-D", "DOCKER-USER", *rule), check=True, timeout=10)
                elif match.returncode != 1:
                    raise RuntimeError("Unable to verify the pilot Docker rule")
            return
        owned = []
        for line in ruleset.stdout.splitlines():
            args = shlex.split(line)
            if args[:2] != ["-A", "DOCKER-USER"] or "--comment" not in args:
                continue
            index = args.index("--comment")
            if args[index + 1:index + 2] == [self.owner]:
                owned.append(args[2:])
        for rule in reversed(owned):
            run(("iptables", "-w", "5", "-D", "DOCKER-USER", *rule), check=True, timeout=10)

    def recover(self, run=subprocess.run):
        """Remove only owned resources after the caller confirms QEMU stopped."""
        def execute(*argv, **kwargs):
            return run(argv, check=True, timeout=10, **kwargs)

        links = json.loads(execute("ip", "-j", "link", "show", capture_output=True).stdout)
        link = next((item for item in links if item["ifname"] == self.host_link), None)
        if link and link.get("ifalias") != self.owner:
            raise RuntimeError("Refused cleanup of veth without pilot ownership")
        objects = json.loads(execute("nft", "-j", "list", "ruleset",
                                     capture_output=True).stdout)["nftables"]
        table = any(o.get("table", {}).get("name") == self.table and
                    o["table"].get("family") == "inet" for o in objects)
        if table and not any(o.get("chain", {}).get("table") == self.table and
                             o["chain"].get("name") == "owner_" + self.session.hex and
                             o["chain"].get("family") == "inet" for o in objects):
            raise RuntimeError("Refused cleanup of nftables table without pilot ownership")
        if link:
            execute("ip", "link", "delete", "dev", self.host_link)
        self.docker_remove(run, recovering=True)
        if table:
            execute("nft", "delete", "table", "inet", self.table)

    def preflight(self, run=subprocess.run):
        """Inspect the host without changing network state."""
        def query(*argv):
            return json.loads(run(argv, check=True, timeout=10, capture_output=True).stdout)

        if Path("/proc/sys/net/ipv4/ip_forward").read_text().strip() != "1":
            raise RuntimeError("Host IPv4 forwarding is disabled")
        if any(link["ifname"] == self.host_link for link in query("ip", "-j", "link", "show")):
            raise RuntimeError("Pilot veth name is already in use")
        routes = query("ip", "-4", "-j", "route", "show", "table", "all")
        if any(self.network.overlaps(IPv4Network(route["dst"], strict=False))
               for route in routes if route.get("dst") not in (None, "default")):
            raise RuntimeError("Pilot egress overlaps an existing route")
        tables = {obj.get("table", {}).get("name")
                  for obj in query("nft", "-j", "list", "tables")["nftables"]}
        if self.table in tables:
            raise RuntimeError("Pilot firewall table already exists")
        selected = query("ip", "-4", "-j", "route", "get", "1.1.1.1")
        if len(selected) != 1 or selected[0].get("dev") != self.uplink:
            raise RuntimeError("Approved uplink does not match the host IPv4 route")
        if self.media:
            listeners = run(("ss", "-H", "-u", "-l", "-n", f"sport = :{self.media.port}"),
                            check=True, timeout=10, capture_output=True, text=True).stdout
            if listeners.strip() or "pcg_public_ice4" in tables:
                raise RuntimeError("QA UDP ingress overlaps an existing listener or pilot")
            addresses = query("ip", "-4", "-j", "address", "show", "dev", self.uplink)
            if not any(info.get("local") == str(self.media.ingress)
                       for entry in addresses for info in entry.get("addr_info", [])):
                raise RuntimeError("QA ingress address is not assigned to the approved uplink")
        docker = self.docker_enabled(run)
        if docker:
            run(("iptables", "-w", "5", "-S", "DOCKER-USER"), check=True,
                timeout=10, capture_output=True)
        run(("nft", "-c", "-f", "-"), check=True, timeout=10, input=self.rules().encode())
        return docker

    @contextmanager
    def activated(self, run=subprocess.run, *, guest_tap=None):
        """Provision an IPv4 uplink into the already-owned staging namespace."""
        def execute(*argv, **kwargs):
            return run(argv, check=True, timeout=10, **kwargs)

        def query(*argv):
            return json.loads(execute(*argv, capture_output=True).stdout)

        if guest_tap is not None and not re.fullmatch(r"pe[0-9a-f]{9}", guest_tap):
            raise ValueError("Expected the session egress TAP")
        docker = self.preflight(run)
        peer = "uplink0"
        interfaces = query("ip", "-n", self.namespace, "-j", "link", "show")
        names = {link["ifname"] for link in interfaces}
        if names & {peer, self.host_link, "guestbr0"}:
            raise RuntimeError("Pilot namespace already has an uplink")

        if guest_tap is not None and guest_tap not in names:
            raise RuntimeError("Pilot egress TAP does not exist")
        rules = self.rules().encode()
        execute("nft", "-f", "-", input=rules)
        created = False
        bridge_created = False
        try:
            if docker:
                for rule in self.docker_rules():
                    execute("iptables", "-w", "5", "-I", "DOCKER-USER", "1", *rule)
            execute("ip", "link", "add", self.host_link, "type", "veth",
                    "peer", "name", peer, "netns", self.namespace)
            created = True
            execute("ip", "link", "set", "dev", self.host_link, "alias", self.owner)
            gateway = self.network.network_address + 1
            execute("ip", "address", "add", f"{gateway}/30", "dev", self.host_link)
            if guest_tap is None:
                execute("ip", "-n", self.namespace, "address", "add", f"{self.source}/30", "dev", peer)
            else:
                execute("ip", "-n", self.namespace, "link", "add", "guestbr0", "type", "bridge")
                bridge_created = True
                for interface in (guest_tap, peer):
                    execute("ip", "-n", self.namespace, "link", "set", "dev", interface,
                            "master", "guestbr0")
                for interface in (guest_tap, "guestbr0"):
                    execute("ip", "-n", self.namespace, "link", "set", "dev", interface, "up")
            execute("ip", "link", "set", "dev", self.host_link, "up")
            execute("ip", "-n", self.namespace, "link", "set", "dev", peer, "up")
            if guest_tap is None:
                execute("ip", "-n", self.namespace, "route", "add", "default", "via", str(gateway), "dev", peer)
            yield self
        finally:
            # Keep guards installed if the link cannot be verified removed.
            if created:
                execute("ip", "link", "delete", "dev", self.host_link)
            if bridge_created:
                execute("ip", "-n", self.namespace, "link", "delete", "dev", "guestbr0")
            if docker:
                self.docker_remove(run)
            execute("nft", "delete", "table", "inet", self.table)

    def rules(self):
        denied = ", ".join(DENIED)
        addresses = ", ".join(map(str, sorted(set(self.administrative_addresses))))
        tap, wan, src = self.host_link, self.uplink, self.source
        from_guest = f'iifname "{tap}" oifname "{wan}" ip saddr {src} ct direction original ct state {{ new, established }}'
        media_nat = ""
        media_ingress = ""
        media_forward = ""
        media_reply = ""
        media_set = ""
        windows_reply = ""
        if self.windows_media:
            port, ingress = self.windows_media_port, self.windows_media_ingress
            media_set = (
                "    set browser_udp { type ipv4_addr . inet_service; }\n"
                "    set browser_ip { type ipv4_addr; }\n"
            )
            # The established generic Steam reply rule must not bypass revocation.
            media_forward = f'''        {from_guest} ip daddr 31.97.46.227 udp dport 27049 counter accept
        {from_guest} ip daddr . udp dport @browser_udp counter accept
        {from_guest} ip daddr @browser_ip udp dport 1024-65535 counter accept
        iifname "{wan}" oifname "{tap}" ip saddr . udp sport @browser_udp ip daddr {src} udp dport {port} ct direction original ct state {{ new, established }} ct status dnat counter accept
        iifname "{wan}" oifname "{tap}" ip saddr @browser_ip ip daddr {src} udp dport {port} ct direction original ct state {{ new, established }} ct status dnat counter accept
'''
            media_ingress = f"""
    chain media_ingress {{
        type nat hook prerouting priority dstnat - 5; policy accept;
        iifname "{wan}" ip saddr . udp sport @browser_udp ip daddr {ingress} udp dport {port} counter dnat ip to {src}:{port}
        iifname "{wan}" ip saddr @browser_ip ip daddr {ingress} udp dport {port} counter dnat ip to {src}:{port}
    }}
"""
            windows_reply = f'''        iifname "{wan}" oifname "{tap}" ip daddr {src} ip saddr . udp sport @browser_udp ct direction reply ct state established ct status snat counter accept
        iifname "{wan}" oifname "{tap}" ip daddr {src} ip saddr @browser_ip ct direction reply ct state established ct status snat counter accept
        iifname "{wan}" oifname "{tap}" ip daddr {src} udp sport 32768-65535 counter drop
'''
        if self.media:
            client, ingress, port = self.media.client, self.media.ingress, self.media.port
            media_nat = f"""
    chain media_dnat {{
        type nat hook prerouting priority dstnat - 5; policy accept;
        iifname "{wan}" ip saddr {client} ip daddr {ingress} udp dport {port} counter dnat ip to {src}:{port}
    }}
"""
            media_forward = f'''        iifname "{wan}" oifname "{tap}" ip saddr {client} ip daddr {src} udp dport {port} ct direction original ct state {{ new, established }} ct status dnat ct original ip daddr {ingress} ct original proto-dst {port} counter accept
        iifname "{tap}" oifname "{wan}" ip saddr {src} ip daddr {client} udp sport {port} ct direction reply ct state established ct status dnat ct original ip daddr {ingress} ct original proto-dst {port} counter accept
'''
        return f"""table inet {self.table} {{
    set denied {{ type ipv4_addr; flags interval; elements = {{ {denied} }}; }}
    set admin {{ type ipv4_addr; elements = {{ {addresses} }}; }}
{media_set}    chain owner_{self.session.hex} {{ }}
    chain local {{
        type filter hook input priority filter - 15; policy accept;
        iifname "{tap}" counter drop
    }}
    chain forward {{
        type filter hook forward priority filter - 15; policy accept;
{media_forward}        iifname "{tap}" ip daddr @denied counter drop
        iifname "{tap}" ip daddr @admin counter drop
        {from_guest} tcp dport {{ {WINDOWS_TCP_PORTS} }} counter accept
        {from_guest} udp dport 27015-27050 counter accept
        {from_guest} ip daddr {{ 1.1.1.1, 9.9.9.9 }} meta l4proto {{ tcp, udp }} th dport 53 counter accept
{windows_reply}        iifname "{wan}" oifname "{tap}" ip daddr {src} ct direction reply ct state established ct status snat counter accept
        iifname "{tap}" counter drop
        oifname "{tap}" counter drop
    }}
{media_nat}{media_ingress}    chain source_nat {{
        type nat hook postrouting priority srcnat - 5; policy accept;
        iifname "{tap}" oifname "{wan}" ip saddr {src} counter masquerade
    }}
}}
"""
