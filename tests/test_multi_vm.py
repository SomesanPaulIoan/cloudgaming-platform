import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from ipaddress import IPv4Network
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import Mock
from uuid import uuid4
from xml.etree import ElementTree as ET

from multi_vm import Budget, Request, Slot, plan
from multi_vm_leases import LeaseConflict, LocalLeases
from staging_qemu import QemuLauncher


class QemuCleanupTests(unittest.TestCase):
    def test_stale_socket_is_ignored_only_after_tracked_process_exits(self):
        with TemporaryDirectory() as directory:
            resources = Mock()
            runtime = resources.load.return_value
            runtime.sockets = Path(directory)
            (runtime.sockets / "qmp.sock").touch()
            launcher = QemuLauncher(resources)
            launcher.qmp = Mock(side_effect=ConnectionRefusedError)
            session, token = uuid4(), uuid4()
            runtime.process.poll.return_value = None
            with self.assertRaises(ConnectionRefusedError):
                launcher.cleanup_verified(session, token)
            resources.release.assert_not_called()

            launcher.qmp.reset_mock()
            runtime.process.poll.return_value = 1
            resources.release.return_value = True
            self.assertTrue(launcher.cleanup_verified(session, token))
            launcher.qmp.assert_not_called()
            resources.wait_stopped.assert_called_once_with(runtime, token)
            resources.release.assert_called_once_with(runtime, session, token)


class MultiVMPlanTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        requests = []
        for index in range(1, 6):
            bdf = f"0000:0{index}:00.0"
            group = self.work / f"group-{index}"
            (group / "devices").mkdir(parents=True)
            for name in (bdf, bdf[:-1] + "1"):
                device = self.work / name
                device.mkdir()
                (device / "boot_vga").write_text("0")
                (device / "reset_method").write_text("flr bus")
                (device / "vendor").write_text("0x10de")
                (device / "iommu_group").symlink_to(group)
                (group / "devices" / name).symlink_to(device)
            slot = Slot(bdf, 52000 + index, IPv4Network(f"172.29.{index}.0/30"),
                        IPv4Network(f"172.31.{index}.0/30"))
            requests.append(Request(uuid4(), slot))
        self.requests = requests
        self.first, self.second = requests[:2]

    def build(self, *requests, budget=Budget(8, 32768, 500_000_000_000)):
        return plan(requests, budget, self.work / "base.qcow2", self.work, sysfs=self.work)

    def test_each_domain_targets_only_its_own_resources(self):
        first, second = self.build(self.first, self.second)
        self.assertTrue(set(first.pci_functions).isdisjoint(second.pci_functions))
        self.assertTrue({first.media_tap, first.egress_tap}.isdisjoint({second.media_tap, second.egress_tap}))
        for domain in (first, second):
            root = ET.fromstring(domain.xml)
            request = domain.request
            self.assertEqual(root.findtext("uuid"), str(request.session))
            paths = {item.get("file") for item in root.findall("./devices/disk/source")}
            self.assertEqual(paths, {str(self.work / str(request.session) / filename)
                                     for filename in ("session.qcow2", "browser.iso")})
            hostdevs = root.findall("./devices/hostdev")
            self.assertEqual(len(hostdevs), 2)
            self.assertTrue(all(item.get("managed") == "no" for item in hostdevs))
            targets = root.findall("./devices/interface/target")
            self.assertEqual({item.get("dev") for item in targets}, {domain.media_tap, domain.egress_tap})
            self.assertTrue(all(item.get("managed") == "no" for item in targets))

    def test_rejects_gpu_uuid_port_subnet_and_capacity_conflicts(self):
        variants = (
            (replace(self.second, slot=self.first.slot), "isolation group"),
            (replace(self.second, session=self.first.session), "Duplicate session"),
            (replace(self.second, slot=replace(self.second.slot, media_port=self.first.slot.media_port)), "UDP port"),
            (replace(self.second, slot=replace(self.second.slot, egress=self.first.slot.media)), "unique private"),
        )
        for candidate, reason in variants:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.build(self.first, candidate)
        for budget, reason in ((Budget(7, 32768, 500_000_000_000), "vcpus"),
                               (Budget(8, 30000, 500_000_000_000), "ram_mib"),
                               (Budget(8, 32768, 400_000_000_000), "storage_bytes")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.build(self.first, self.second, budget=budget)

    def test_refuses_boot_gpu(self):
        (self.work / self.first.slot.gpu / "boot_vga").write_text("1")
        with self.assertRaisesRegex(ValueError, "Boot display"):
            self.build(self.first)
        domain, = plan([self.first], Budget(8, 32768, 500_000_000_000),
                       self.work / "base.qcow2", self.work, sysfs=self.work,
                       approved_boot_gpu=self.first.slot.gpu)
        self.assertEqual(domain.pci_functions, (self.first.slot.gpu, self.first.slot.gpu[:-1] + "1"))

    def store(self, budget=Budget(20, 81920, 1_250_000_000_000, 250)):
        return LocalLeases(self.work / "leases.db", budget, self.work / "windows.qcow2",
                           self.work, sysfs=self.work)

    def test_five_windows_leases_recover_and_replace_one(self):
        requests = [replace(request, guest="windows11", storage_bytes=None, media_mbps=50) for request in self.requests]
        store = self.store()
        with ThreadPoolExecutor(max_workers=5) as workers:
            tokens = list(workers.map(store.reserve, requests))
        for request, token in zip(requests, tokens):
            store.mark_running(request.session, token)

        store = self.store()
        self.assertEqual(len(store.active()), 5)
        second, token = requests[1], tokens[1]
        store.begin_cleanup(second.session, token)
        replacement = replace(second, session=uuid4())
        with self.assertRaisesRegex(ValueError, "isolation group|vcpus"):
            store.reserve(replacement)
        with self.assertRaises(LeaseConflict):
            store.acknowledge_cleanup(second.session, uuid4())
        store.acknowledge_cleanup(second.session, token)
        replacement_token = store.reserve(replacement)
        store.mark_running(replacement.session, replacement_token)
        store.acknowledge_cleanup(second.session, token)
        with self.assertRaises(LeaseConflict):
            store.reserve(second)
        self.assertEqual({request.session for request, _, state in store.active() if state == "running"},
                         {replacement.session, *(request.session for i, request in enumerate(requests) if i != 1)})

    def test_two_claims_for_one_gpu_commit_only_once(self):
        first = self.first
        competing = replace(first, session=uuid4())
        start = Barrier(2)
        store = self.store()

        def reserve(request):
            start.wait(timeout=2)
            try:
                return store.reserve(request)
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(reserve, [first, competing]))
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(len(store.active()), 1)

    def test_windows_profile_has_independent_nvram_tpm_and_synthetic_clock(self):
        requests = [replace(r, guest="windows11", storage_bytes=None, media_mbps=50) for r in self.requests]
        budget = Budget(20, 81920, 400_000_000_000, 250)
        domains = self.build(*requests, budget=budget)
        for domain in domains:
            xml = ET.fromstring(domain.xml)
            self.assertEqual(xml.findtext("./os/nvram"),
                             str(self.work / str(domain.request.session) / "UEFI_VARS.fd"))
            self.assertEqual(xml.find("./devices/tpm/backend").get("version"), "2.0")
            self.assertIsNotNone(xml.find("./os/firmware/feature[@name='enrolled-keys']"))
            self.assertEqual(xml.find("./clock/timer[@name='hpet']").get("present"), "no")
            self.assertEqual(xml.find("./clock/timer[@name='hypervclock']").get("present"), "yes")
            for name in ("vpindex", "synic", "stimer"):
                self.assertEqual(xml.find(f"./features/hyperv/{name}").get("state"), "on")
            resources = Mock()
            with self.assertRaisesRegex(ValueError, "cannot start a Windows domain"):
                QemuLauncher(resources).start_or_reconcile(domain, uuid4(), self.work)
            resources.prepare.assert_not_called()
        with self.assertRaisesRegex(ValueError, "media_mbps"):
            self.build(*requests, budget=replace(budget, media_mbps=249))

    @unittest.skipUnless(shutil.which("qemu-img"), "requires qemu-img")
    def test_windows_worker_reconciles_disk_and_keeps_failed_cleanup_reserved(self):
        from subprocess import run
        from windows_worker import WindowsWorker

        class Launcher:
            def __init__(self):
                self.owners = {}
                self.cleanup_ok = False

            def start_or_reconcile(self, domain, token, disk):
                self.owners.setdefault(domain.request.session, (token, disk))
                assert self.owners[domain.request.session] == (token, disk)

            def cleanup_verified(self, session, token):
                owner, disk = self.owners[session]
                assert owner == token
                if self.cleanup_ok:
                    disk.unlink()
                    disk.parent.rmdir()
                    del self.owners[session]
                return self.cleanup_ok

        store = self.store()
        run(["qemu-img", "create", "-f", "qcow2", str(store.backing), "64G"], check=True, capture_output=True)
        store.backing.chmod(0o444)
        request = replace(self.first, guest="windows11", storage_bytes=None, media_mbps=50)
        launcher = Launcher()
        worker = WindowsWorker(store, launcher)
        token = worker.start(request)
        restarted = WindowsWorker(self.store(), launcher)
        self.assertEqual(restarted.start(request), token)
        self.assertFalse(restarted.stop(request.session, token))
        self.assertEqual(store.active()[0][2], "cleaning")
        launcher.cleanup_ok = True
        self.assertTrue(restarted.stop(request.session, token))
        self.assertEqual(store.active(), [])
        self.assertTrue(worker.stop(request.session, token))
        with self.assertRaises(LeaseConflict):
            worker.stop(request.session, uuid4())

    @unittest.skipUnless(shutil.which("qemu-img"), "requires qemu-img")
    def test_windows_worker_fences_cleanup_until_guest_save_is_confirmed(self):
        from subprocess import run
        from unittest.mock import call, patch
        from windows_worker import WindowsSaveSeat, WindowsWorker

        store = self.store()
        run(["qemu-img", "create", "-f", "qcow2", str(store.backing), "64G"],
            check=True, capture_output=True)
        store.backing.chmod(0o444)
        request = replace(self.first, guest="windows11", storage_bytes=None, media_mbps=50)
        launcher = Mock()
        launcher.resources.setup_leases = ()
        launcher.run_windows_powershell.side_effect = [
            '{"status":"RESTORED","count":0}', '{"status":"CONFLICT"}',
            '{"status":"NO_LOCAL_SAVE"}',
        ]
        launcher.cleanup_verified.side_effect = [False, True]
        seat = WindowsSaveSeat(r"C:\CloudGaming\Sync-GtaStorySaves.ps1",
                               r"C:\Users\Player\Profiles", r"C:\CloudGaming\Session",
                               "https://controller.example/internal/game-save", "25971420")
        worker = WindowsWorker(store, launcher, save_seat=lambda session, token: seat)
        with patch("shutil.disk_usage", return_value=shutil._ntuple_diskusage(10**12, 0, 10**12)):
            token = worker.start(request)
        identity = (request.session, token)
        self.assertEqual(launcher.mock_calls[1:3], [
            call.run_windows_powershell(*identity, seat.args("Restore")),
            call.start_windows_game(*identity),
        ])
        with self.assertRaisesRegex(RuntimeError, "Unverified Windows save receipt"):
            worker.stop(*identity)
        self.assertEqual(store.active()[0][2], "cleaning")
        launcher.cleanup_verified.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "save seat was removed"):
            WindowsWorker(self.store(), launcher).stop(*identity)
        self.assertFalse(worker.stop(*identity))
        self.assertTrue(WindowsWorker(self.store(), launcher,
                                      save_seat=lambda session, token: seat).stop(*identity))
        self.assertEqual(launcher.run_windows_powershell.call_count, 3)
        self.assertEqual(store.active(), [])

    @unittest.skipUnless(shutil.which("qemu-img"), "requires qemu-img")
    def test_persistent_windows_checkpoints_if_gta_waits_for_quit_confirmation(self):
        from subprocess import run
        from unittest.mock import call, patch
        from windows_worker import WindowsGameCloseTimeout, WindowsSaveSeat, WindowsWorker

        store = self.store()
        run(["qemu-img", "create", "-f", "qcow2", str(store.backing), "64G"],
            check=True, capture_output=True)
        store.backing.chmod(0o444)
        request = replace(self.first, guest="windows11", storage_bytes=None, media_mbps=50)
        launcher = Mock()
        launcher.resources.setup_leases = ()
        launcher.resources.profile_leases = {request.session: self.work / "profile"}
        launcher.revoke_windows_stream_and_stop_game.side_effect = WindowsGameCloseTimeout
        launcher.run_windows_powershell.side_effect = [
            '{"status":"RESTORED","count":0}', '{"status":"NO_LOCAL_SAVE"}',
        ]
        seat = WindowsSaveSeat(r"C:\CloudGaming\Sync-GtaStorySaves.ps1",
                              r"C:\Users\Player\Profiles", r"C:\CloudGaming\Session",
                              "https://controller.example/internal/game-save", "25971420")
        worker = WindowsWorker(store, launcher, save_seat=lambda session, token: seat)
        with patch("shutil.disk_usage", return_value=shutil._ntuple_diskusage(10**12, 0, 10**12)):
            token = worker.start(request)
        identity = (request.session, token)
        self.assertTrue(worker.stop(*identity))
        self.assertEqual(launcher.mock_calls[-3:], [
            call.revoke_windows_stream_and_stop_game(*identity),
            call.run_windows_powershell(*identity, seat.args("Checkpoint") + ["-AllowActiveCheckpoint"]),
            call.cleanup_verified(*identity),
        ])

    @unittest.skipUnless(shutil.which("qemu-img"), "requires qemu-img")
    def test_windows_installer_is_offline_and_verifies_input_media(self):
        from hashlib import sha256
        from windows_image import prepare_installer

        media = (self.work / "windows.iso", self.work / "drivers.iso")
        for source in media:
            source.write_bytes(source.name.encode())
        hashes = [sha256(source.read_bytes()).hexdigest() for source in media]
        with self.assertRaisesRegex(ValueError, "checksum"):
            prepare_installer(self.work, media[0], "0"*64, media[1], hashes[1])
        definition = prepare_installer(self.work, media[0], hashes[0], media[1], hashes[1])
        xml = ET.parse(definition)
        self.assertEqual(xml.findall("./devices/interface"), [])
        self.assertEqual(xml.find("./devices/graphics").get("listen"), "127.0.0.1")
        cdroms = xml.findall("./devices/disk[@device='cdrom']")
        self.assertEqual(len(cdroms), 2)
        self.assertTrue(all(item.find("readonly") is not None for item in cdroms))
        self.assertTrue((definition.parent / "windows.qcow2").exists())

    @unittest.skipUnless(shutil.which("qemu-img"), "requires qemu-img")
    def test_80gb_thin_default_and_shared_read_only_disk(self):
        from subprocess import run
        from windows_storage import attach_readonly_library, storage_report

        request = replace(self.first, guest="windows11", storage_bytes=None, media_mbps=50)
        self.assertEqual(request.storage_bytes, 80_000_000_000)
        report = storage_report(self.work, [request])
        self.assertEqual(report["allocated_bytes"], 0)
        self.assertGreaterEqual(report["remaining_growth_bytes"], request.storage_bytes)
        library = self.work / "library.qcow2"
        run(["qemu-img", "create", "-f", "qcow2", str(library), "64M"], check=True, capture_output=True)
        domain, = self.build(request, budget=Budget(4, 16384, request.storage_bytes, 50))
        root = ET.fromstring(domain.xml)
        with self.assertRaises(ValueError):
            attach_readonly_library(root, library)
        library.chmod(0o444)
        attach_readonly_library(root, library)
        shared = root.findall("./devices/disk")[-1]
        self.assertEqual(shared.find("target").get("dev"), "vdb")
        self.assertIsNotNone(shared.find("readonly"))

    def test_rig3_staging_is_blocked_even_without_a_live_session(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        with patch("windows_storage.os.uname", return_value=SimpleNamespace(
                nodename="paul-ioan-somesan-rig-ai-3")):
            with self.assertRaisesRegex(RuntimeError, "Rig 3 is protected"):
                self.store()
        self.assertFalse((self.work / "leases.db").exists())

    def test_storage_rejection_does_not_leave_an_allocation(self):
        store = self.store()

        def reject(_):
            raise RuntimeError("Insufficient physical space")

        with self.assertRaisesRegex(RuntimeError, "Insufficient physical space"):
            store.reserve(self.first, admit=reject)
        self.assertEqual(store.active(), [])

    def test_windows_reserves_full_qcow_growth_and_keeps_host_floor(self):
        from unittest.mock import patch
        from windows_storage import GIB, storage_report

        first = replace(self.first, guest="windows11", storage_bytes=96 * GIB, media_mbps=50)
        second = replace(first, session=uuid4())
        usage = shutil._ntuple_diskusage(1830 * GIB, 1445 * GIB, 385 * GIB)
        with patch("shutil.disk_usage", return_value=usage):
            one = storage_report(self.work, [first])
            two = storage_report(self.work, [first, second])
            self.assertGreater(one["remaining_growth_bytes"], 96 * GIB)
            self.assertEqual(one["host_reserve_bytes"], usage.total // 8)
            self.assertEqual(one["status"], "ok")
            self.assertEqual(two["status"], "blocked")
            self.assertEqual(storage_report(self.work, [self.first])["host_reserve_bytes"], usage.total // 5)

    @unittest.skipUnless(shutil.which("qemu-img"), "requires qemu-img")
    def test_ubuntu_worker_copies_session_seed_and_rejects_changed_seed(self):
        from subprocess import run
        from windows_worker import UbuntuWorker

        class Launcher:
            def start_or_reconcile(self, domain, token, disk):
                root = ET.fromstring(domain.xml)
                self.seed = Path(root.find("./devices/disk[@device='cdrom']/source").get("file"))
                self.token = token

        store = self.store()
        run(["qemu-img", "create", "-f", "qcow2", str(store.backing), "32G"],
            check=True, capture_output=True)
        store.backing.chmod(0o444)
        seed = self.work / "cloud-init.iso"
        iso = bytes(32769) + b"CD001"
        seed.write_bytes(iso)
        launcher = Launcher()
        worker = UbuntuWorker(store, launcher)
        request = replace(self.first, storage_bytes=64 * 1024**3)
        token = worker.start(request, seed=seed)
        self.assertEqual(launcher.seed.read_bytes(), iso)
        self.assertEqual(worker.start(request, seed=seed), token)
        seed.write_bytes(iso + b"changed")
        with self.assertRaisesRegex(RuntimeError, "seed changed"):
            worker.start(request, seed=seed)
        self.assertEqual(launcher.seed.read_bytes(), iso)

    def test_persistent_limit_serializes_independent_workers_and_holds_cleanup(self):
        def registry(capacity=None):
            return LocalLeases(self.work / "leases.db", Budget(8, 32768, 500_000_000_000),
                               self.work / "base.qcow2", self.work, sysfs=self.work,
                               capacity=capacity)

        first = registry(1)
        second = registry()
        start = Barrier(2, timeout=3)

        def admit(store, request):
            start.wait()
            try:
                return store.reserve(request)
            except LeaseConflict as failure:
                self.assertIn("capacity reached", str(failure))
                return None

        with ThreadPoolExecutor(max_workers=2) as workers:
            outcomes = [workers.submit(admit, store, request) for store, request
                        in zip((first, second), self.requests)]
            tokens = [result.result() for result in outcomes]
        self.assertEqual(sum(token is not None for token in tokens), 1)
        index = next(i for i, token in enumerate(tokens) if token is not None)
        winner, loser = self.requests[index], self.requests[1-index]
        first.begin_cleanup(winner.session, tokens[index])
        with self.assertRaisesRegex(LeaseConflict, "capacity reached"):
            second.reserve(loser)
        with self.assertRaisesRegex(LeaseConflict, "different capacity"):
            registry(2)
        first.acknowledge_cleanup(winner.session, tokens[index])
        self.assertIsNotNone(second.reserve(loser))
