"""Fail-closed network allocation for a disposable staging VM.

The namespace has no uplink, route to the host, bridge or public listener.
Media for this profile is carried over vsock by the session relay.
"""
from dataclasses import dataclass
import ipaddress
import json
import re
import subprocess
from uuid import UUID


@dataclass(frozen=True)
class IsolatedNetwork:
    session: UUID
    media_tap: str
    egress_tap: str

    def __post_init__(self):
        if not isinstance(self.session, UUID):
            raise ValueError("Expected a session UUID")
        if self.media_tap == self.egress_tap or any(
            not re.fullmatch(r"p[me][0-9a-f]{9}", tap)
            for tap in (self.media_tap, self.egress_tap)
        ):
            raise ValueError("Expected two distinct pilot TAP names")

    @property
    def namespace(self):
        return "pcg-staging-" + str(self.session)

    def _within(self, *args):
        return ("ip", "-n", self.namespace, *args)

    def create(self, operator_uid, run=subprocess.run):
        if type(operator_uid) is not int or operator_uid <= 0:
            raise ValueError("TAP owner must be an unprivileged UID")
        # An existing namespace is never adopted or removed on create failure.
        run(("ip", "netns", "add", self.namespace), check=True)
        try:
            for tap in (self.media_tap, self.egress_tap):
                run(self._within("tuntap", "add", "dev", tap, "mode", "tap",
                                 "user", str(operator_uid)), check=True)
            self.verify(run)
        except BaseException:
            self.cleanup(run)
            raise

    def verify(self, run=subprocess.run):
        links = json.loads(run(self._within("-j", "link", "show"),
                               capture_output=True, check=True).stdout)
        if {link["ifname"] for link in links} != {"lo", self.media_tap, self.egress_tap}:
            raise RuntimeError("Unexpected namespace interface")
        if any(link.get("master") for link in links):
            raise RuntimeError("Pilot interface attached to a bridge")
        addresses = json.loads(run(self._within("-j", "address", "show"),
                                   capture_output=True, check=True).stdout)
        if any(interface.get("addr_info") for interface in addresses
               if interface["ifname"] != "lo"):
            raise RuntimeError("Pilot interface has a host address")
        for family in ("-4", "-6"):
            routes = json.loads(run(self._within(family, "-j", "route", "show", "table", "all"),
                                    capture_output=True, check=True).stdout)
            for route in routes:
                if route.get("dev") != "lo" or (
                    route.get("dst") != "::1" and
                    not self._loopback_v4(route.get("dst", "default"))
                ):
                    raise RuntimeError("Unexpected route in pilot namespace")

    @staticmethod
    def _loopback_v4(value):
        try:
            network = ipaddress.IPv4Network(value, strict=False)
            return network.subnet_of(ipaddress.IPv4Network("127.0.0.0/8"))
        except ValueError:
            return False

    def cleanup(self, run=subprocess.run):
        contents = run(("ip", "netns", "pids", self.namespace),
                       capture_output=True, check=True).stdout
        if contents.strip():
            raise RuntimeError("Refused network cleanup while a process owns the namespace")
        run(("ip", "netns", "delete", self.namespace), check=True)
