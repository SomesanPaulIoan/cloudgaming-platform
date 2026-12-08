import unittest
from ipaddress import IPv4Address, IPv4Network
from uuid import uuid4

from staging_egress import QaUdpIngress, SteamEgress


class SteamEgressTests(unittest.TestCase):
    def test_external_qa_browser_exception_is_scoped_to_its_media_endpoint(self):
        browser = IPv4Address("86.124.100.90")
        hostinger = IPv4Address("31.97.46.227")
        ingress = IPv4Address("192.168.1.136")
        network = IPv4Network("172.31.241.0/30")
        plan = SteamEgress(uuid4(), network, "eno1", (browser, hostinger),
                           QaUdpIngress(browser, ingress, 51000))
        self.assertEqual(plan.media.port, 51000)
        with self.assertRaises(ValueError):
            QaUdpIngress(browser, ingress, 52000)
        with self.assertRaises(ValueError):
            SteamEgress(uuid4(), network, "eno1", (browser, hostinger),
                        QaUdpIngress(hostinger, ingress, 51000))

    def test_launch_ports_are_bound_to_their_own_host(self):
        from staging_topology import QA_STREAM_TARGETS, RIG_SLOTS, session_media_port

        browser = IPv4Address("8.8.8.8")
        for rig, (_, ingress, _) in QA_STREAM_TARGETS.items():
            ports = [session_media_port(rig, bdf[5:7]) for bdf in RIG_SLOTS[rig]]
            for port in ports:
                self.assertEqual(QaUdpIngress(browser, IPv4Address(ingress), port).port, port)
            with self.assertRaises(ValueError):
                QaUdpIngress(browser, IPv4Address(ingress), max(ports) + 1)

    def test_separate_policy_per_namespace_and_default_deny(self):
        admin = (IPv4Address("31.97.46.227"),)
        a = SteamEgress(uuid4(), IPv4Network("172.31.240.0/30"), "eno2", admin)
        b = SteamEgress(uuid4(), IPv4Network("172.31.241.0/30"), "eno2", admin)
        rules = a.rules()
        self.assertNotIn(b.table, rules)
        self.assertNotIn(b.host_link, rules)
        self.assertIn(f'iifname "{a.host_link}" ip daddr @admin counter drop', rules)
        self.assertIn(f'iifname "{a.host_link}" counter drop', rules)
        self.assertIn(f'oifname "{a.host_link}" counter drop', rules)
        self.assertIn("ct direction reply ct state established ct status snat", rules)
        self.assertIn("100.64.0.0/10", rules)
        self.assertIn("172.31.240.2", rules)

    def test_windows_egress_allows_reviewed_blizzard_auth_ports(self):
        plan = SteamEgress(
            uuid4(), IPv4Network("172.31.240.0/30"), "eno2",
            (IPv4Address("31.97.46.227"),), windows_media=True,
            windows_media_port=52000,
            windows_media_ingress=IPv4Address("192.168.1.115"),
        )
        rules = plan.rules()
        self.assertIn(
            "tcp dport { 80, 443, 1119, 3724, 6113, 27015-27050 }",
            rules,
        )
        self.assertIn(f'iifname "{plan.host_link}" counter drop', rules)
        self.assertIn(
            'ip saddr . udp sport @browser_udp ip daddr 192.168.1.115 '
            'udp dport 52000 counter dnat ip to 172.31.240.2:52000',
            rules,
        )
        self.assertIn(
            'iifname "eno2" oifname "' + plan.host_link +
            '" ip saddr . udp sport @browser_udp ip daddr 172.31.240.2 '
            'udp dport 52000 ct direction original ct state { new, established } '
            'ct status dnat counter accept',
            rules,
        )
        self.assertIn("set browser_ip { type ipv4_addr; }", rules)
        self.assertIn(
            'iifname "eno2" ip saddr @browser_ip ip daddr 192.168.1.115 '
            'udp dport 52000 counter dnat ip to 172.31.240.2:52000',
            rules,
        )
        self.assertIn(
            'ip daddr @browser_ip udp dport 1024-65535 counter accept',
            rules,
        )

    def test_windows_media_ingress_requires_an_exact_private_endpoint(self):
        with self.assertRaises(ValueError):
            SteamEgress(
                uuid4(), IPv4Network("172.31.240.0/30"), "eno2",
                (IPv4Address("31.97.46.227"),), windows_media=True,
            )
        with self.assertRaises(ValueError):
            SteamEgress(
                uuid4(), IPv4Network("172.31.240.0/30"), "eno2",
                (IPv4Address("31.97.46.227"),), windows_media=True,
                windows_media_port=52000,
                windows_media_ingress=IPv4Address("8.8.8.8"),
            )

    def test_qa_webrtc_opening_matches_one_client_and_original_destination(self):
        client = IPv4Address("8.8.8.8")
        ingress = IPv4Address("192.168.1.137")
        plan = SteamEgress(uuid4(), IPv4Network("172.31.241.0/30"), "eno2",
                           (IPv4Address("31.97.46.227"),), QaUdpIngress(client, ingress, 50000))
        rules = plan.rules()
        self.assertIn('ip saddr 8.8.8.8 ip daddr 192.168.1.137 udp dport 50000 counter dnat ip to 172.31.241.2:50000', rules)
        self.assertIn('ct direction original ct state { new, established } ct status dnat', rules)
        self.assertIn('ct direction reply ct state established ct status dnat', rules)
        self.assertIn(f'iifname "{plan.host_link}" ip daddr @admin counter drop', rules)
        self.assertEqual(len(plan.docker_rules()), 4)
        for rule in plan.docker_rules()[2:]:
            self.assertIn("8.8.8.8", rule)
            self.assertIn("--ctorigdstport", rule)
        with self.assertRaises(ValueError):
            SteamEgress(uuid4(), plan.network, plan.uplink, (client,), plan.media)
        for address, port in (("100.64.1.1", 50000), ("224.0.1.1", 50000), ("8.8.8.8", 22)):
            with self.assertRaises(ValueError):
                QaUdpIngress(IPv4Address(address), ingress, port)

    def test_renderer_refuses_unscoped_input(self):
        admin = (IPv4Address("31.97.46.227"),)
        with self.assertRaises(ValueError):
            SteamEgress(uuid4(), IPv4Network("172.31.240.0/24"), "eno2", admin)
        with self.assertRaises(ValueError):
            SteamEgress(uuid4(), IPv4Network("172.31.240.0/30"), 'eno2" }', admin)
        with self.assertRaises(ValueError):
            SteamEgress(uuid4(), IPv4Network("172.31.240.0/30"), "eno2", ())

    def test_activation_installs_policy_before_link_and_removes_link_before_policy(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import patch

        plan = SteamEgress(uuid4(), IPv4Network("172.31.240.0/30"), "eno2",
                           (IPv4Address("31.97.46.227"),))
        calls = []

        def run(argv, **kwargs):
            calls.append(argv)
            if argv[:5] == ("ip", "-4", "-j", "route", "get"):
                return SimpleNamespace(stdout='[{"dev":"eno2"}]')
            return SimpleNamespace(stdout=json.dumps({"nftables": []} if argv[0] == "nft" else []))

        with patch("staging_egress.Path.read_text", return_value="1\n"):
            with plan.activated(run):
                self.assertEqual(calls[-1][4:7], ("add", "default", "via"))
        apply = calls.index(("nft", "-f", "-"))
        link = next(i for i, argv in enumerate(calls) if argv[:3] == ("ip", "link", "add"))
        self.assertLess(apply, link)
        self.assertEqual(calls[-2], ("ip", "link", "delete", "dev", plan.host_link))
        self.assertEqual(calls[-1], ("nft", "delete", "table", "inet", plan.table))

    def test_link_delete_failure_preserves_firewall(self):
        import json
        from subprocess import CalledProcessError
        from types import SimpleNamespace
        from unittest.mock import patch

        plan = SteamEgress(uuid4(), IPv4Network("172.31.240.0/30"), "eno2",
                           (IPv4Address("31.97.46.227"),))
        calls = []

        def run(argv, **kwargs):
            calls.append(argv)
            if argv[:5] == ("ip", "-4", "-j", "route", "get"):
                return SimpleNamespace(stdout='[{"dev":"eno2"}]')
            if argv[:3] == ("ip", "link", "delete"):
                raise CalledProcessError(1, argv)
            return SimpleNamespace(stdout=json.dumps({"nftables": []} if argv[0] == "nft" else []))

        with patch("staging_egress.Path.read_text", return_value="1\n"):
            with self.assertRaises(CalledProcessError), plan.activated(run):
                pass
        self.assertNotIn(("nft", "delete", "table", "inet", plan.table), calls)

    def test_guest_bridge_uses_only_namespace_links(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import patch

        plan = SteamEgress(uuid4(), IPv4Network("172.31.241.0/30"), "eno2",
                           (IPv4Address("31.97.46.227"),))
        guest = "pe000041000"
        calls = []

        def run(argv, **kwargs):
            calls.append(argv)
            if argv[:5] == ("ip", "-4", "-j", "route", "get"):
                return SimpleNamespace(stdout='[{"dev":"eno2"}]')
            if argv[:3] == ("ip", "-n", plan.namespace) and argv[-3:] == ("-j", "link", "show"):
                return SimpleNamespace(stdout=json.dumps([{"ifname": guest}]))
            return SimpleNamespace(stdout=json.dumps({"nftables": []} if argv[0] == "nft" else []))

        with patch("staging_egress.Path.read_text", return_value="1\n"), plan.activated(run, guest_tap=guest):
            for member in (guest, "uplink0"):
                self.assertIn(("ip", "-n", plan.namespace, "link", "set", "dev", member,
                               "master", "guestbr0"), calls)
            self.assertFalse(any("route" in argv and "add" in argv for argv in calls))
        self.assertEqual(calls[-3], ("ip", "link", "delete", "dev", plan.host_link))
        self.assertEqual(calls[-2], ("ip", "-n", plan.namespace, "link", "delete", "dev", "guestbr0"))

    def test_recovery_requires_owned_link_and_table(self):
        import json
        from types import SimpleNamespace

        plan = SteamEgress(uuid4(), IPv4Network("172.31.241.0/30"), "eno2",
                           (IPv4Address("31.97.46.227"),))
        deletions = []
        alias = ""
        marker = False

        def run(argv, **kwargs):
            if "delete" in argv:
                deletions.append(argv)
            if argv[0] == "ip":
                return SimpleNamespace(stdout=json.dumps([{"ifname": plan.host_link, "ifalias": alias}]))
            objects = [{"table": {"name": plan.table, "family": "inet"}}]
            if marker:
                objects.append({"chain": {"table": plan.table, "family": "inet",
                                          "name": "owner_" + plan.session.hex}})
            return SimpleNamespace(stdout=json.dumps({"nftables": objects}))

        with self.assertRaisesRegex(RuntimeError, "veth without pilot ownership"):
            plan.recover(run)
        alias = plan.owner
        with self.assertRaisesRegex(RuntimeError, "table without pilot ownership"):
            plan.recover(run)
        self.assertEqual(deletions, [])
        marker = True
        plan.recover(run)
        self.assertEqual(deletions, [("ip", "link", "delete", "dev", plan.host_link),
                                     ("nft", "delete", "table", "inet", plan.table)])

    def test_docker_rules_are_tagged_scoped_and_ordered_behind_nft_guard(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import patch

        plan = SteamEgress(uuid4(), IPv4Network("172.31.241.0/30"), "eno2",
                           (IPv4Address("31.97.46.227"),))
        calls = []

        def run(argv, **kwargs):
            calls.append(argv)
            if argv[:5] == ("ip", "-4", "-j", "route", "get"):
                return SimpleNamespace(stdout='[{"dev":"eno2"}]')
            if argv[0] == "iptables":
                if argv == ("iptables", "-w", "5", "-S"):
                    # FORWARD may have lost its jump since the pilot installed its rules.
                    return SimpleNamespace(stdout="-P FORWARD DROP\n-N DOCKER-USER\n", returncode=0)
                return SimpleNamespace(stdout="-P FORWARD DROP\n-A FORWARD -j DOCKER-USER\n", returncode=0)
            return SimpleNamespace(stdout=json.dumps({"nftables": []} if argv[0] == "nft" else []))

        with patch("staging_egress.Path.read_text", return_value="1\n"), plan.activated(run):
            pass
        installs = [i for i, call in enumerate(calls) if "-I" in call]
        deletes = [i for i, call in enumerate(calls) if "-D" in call]
        self.assertEqual(len(installs), 2)
        self.assertEqual(len(deletes), 2)
        self.assertLess(calls.index(("nft", "-f", "-")), min(installs))
        self.assertLess(calls.index(("ip", "link", "delete", "dev", plan.host_link)), min(deletes))
        self.assertLess(max(deletes), calls.index(("nft", "delete", "table", "inet", plan.table)))
        self.assertTrue(all(plan.owner in calls[i] and plan.host_link in calls[i] for i in installs + deletes))
