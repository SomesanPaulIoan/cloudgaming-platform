import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET

from scheduler import choose
from vm import Image, domain_xml, functions, overlay


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.gpu = dict(uuid="gpu", state="AVAILABLE", eligible=True, healthy=True, exclusive=True)
        self.rig = dict(id="rig", online=True, execution_enabled=True, ram_free=32 * 2**30,
                        cpu_free=8, disk_free=900_000_000_000, disk_total=1_000_000_000_000,
                        reserved_disk=0, gpus=[self.gpu])

    def test_available(self):
        self.assertEqual(choose([self.rig], set()), ("rig", "gpu"))
        self.assertIsNone(choose([self.rig], {("rig", "gpu")}))

    def test_exclusions(self):
        for state in ("UNKNOWN", "VAST_OCCUPIED", "ERROR", "MAINTENANCE", "MINING", "GAMING"):
            self.gpu["state"] = state
            self.assertIsNone(choose([self.rig], set()), state)
        self.gpu["state"] = "MINING"
        self.gpu["independent_miner"] = True
        self.assertEqual(choose([self.rig], set()), ("rig", "gpu"))
        self.gpu["exclusive"] = False
        self.assertIsNone(choose([self.rig], set()))

    def test_low_disk(self):
        self.rig["disk_free"] = 449_999_999_999
        self.assertIsNone(choose([self.rig], set()))


class DomainTests(unittest.TestCase):
    def test_xml_uses_both_functions(self):
        session = uuid4()
        image = Image("ubuntu", "24.04", Path("/base.qcow2"))
        root = ET.fromstring(domain_xml(session, image, Path("/session.qcow2"),
                                        "gaming", ["0000:c1:00.0", "0000:c1:00.1"]))
        self.assertEqual(root.findtext("uuid"), str(session))
        self.assertEqual([node.get("function") for node in root.findall(".//hostdev/source/address")],
                         ["0x0", "0x1"])

    @unittest.skipUnless(os.environ.get("TEST_PCI"), "real sysfs candidate not configured")
    def test_real_group(self):
        bdf = os.environ["TEST_PCI"]
        self.assertEqual(functions(bdf), [bdf, bdf[:-1] + "1"])

    @unittest.skipUnless(os.environ.get("TEST_QEMU_IMG"), "qemu-img not configured")
    def test_real_overlay(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            base = Path(directory) / "base.qcow2"
            binary = os.environ["TEST_QEMU_IMG"]
            subprocess.run([binary, "create", "-f", "qcow2", str(base), "1G"], check=True,
                           capture_output=True)
            base.chmod(0o444)
            image = Image("ubuntu", "24.04", base, disk_bytes=1024**3)
            path = overlay(image, directory, uuid4(), qemu_img=binary)
            self.assertTrue(path.exists())
            self.assertLess(path.stat().st_blocks * 512, 10_000_000)
            with self.assertRaisesRegex(RuntimeError, "Insufficient"):
                overlay(image, directory, uuid4(), reserved_bytes=10**16, qemu_img=binary)

    def test_smoke_domain_without_network(self):
        base = Path("/golden.qcow2")
        root = ET.fromstring(domain_xml(uuid4(), Image("ubuntu", "24.04", base), base,
                                        None, ["0000:c1:00.0", "0000:c1:00.1"],
                                        seed=Path("/probe.iso")))
        self.assertIsNone(root.find("./devices/interface"))
        self.assertEqual(root.find("./devices/disk[@device='cdrom']/source").get("file"), "/probe.iso")
        self.assertIsNotNone(root.find("./devices/console"))
