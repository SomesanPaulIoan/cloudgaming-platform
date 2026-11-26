"""Staging worker lifecycle shared by Ubuntu and Windows launchers."""
from contextlib import contextmanager
from dataclasses import replace
import fcntl
from hashlib import file_digest
import json
import shutil
import subprocess
from pathlib import Path
from uuid import UUID
from xml.etree import ElementTree as ET

from multi_vm import plan
from vm import Image, overlay
from windows_storage import attach_readonly_library, guard_rig, inspect_capacity


class StagingWorker:
    guest = None

    def __init__(self, leases, launcher, *, library=None, hardware_pilot=False):
        guard_rig(ubuntu_pilot=hardware_pilot and self.guest == "ubuntu")
        self.leases = leases
        self.launcher = launcher
        self.library = Path(library).resolve(strict=True) if library else None
        self.workspace = Path(leases.workspace).resolve(strict=True)

    @contextmanager
    def _exclusive_session(self, session):
        if not isinstance(session, UUID):
            raise ValueError("Expected a session UUID")
        # Keep lock inodes stable across VM cleanup and worker restarts.
        locks = self.workspace / ".locks"
        locks.mkdir(mode=0o700, exist_ok=True)
        with (locks / str(session)).open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def start(self, request, *, seed=None):
        if request.guest != self.guest:
            raise ValueError("Guest profile does not match this staging worker")
        if self.guest == "ubuntu":
            if seed is None:
                raise ValueError("Ubuntu requires a session-specific ISO seed")
            seed = Path(seed).resolve(strict=True)
            with seed.open("rb") as source:
                source.seek(32769)
                if source.read(5) != b"CD001" or seed.stat().st_size > 100 * 1024**2:
                    raise ValueError("Expected a valid session ISO")
        elif seed is not None:
            raise ValueError("Windows staging does not accept an Ubuntu seed")
        with self._exclusive_session(request.session):
            token = self.leases.reserve(request, admit=lambda requests: inspect_capacity(self.workspace, requests))
            domain, = plan([request], self.leases.budget, self.leases.backing,
                           self.workspace, sysfs=self.leases.sysfs,
                           approved_boot_gpu=getattr(self.leases, "approved_boot_gpu", None))
            if self.library:
                root = ET.fromstring(domain.xml)
                attach_readonly_library(root, self.library)
                domain = replace(domain, xml=ET.tostring(root, encoding="unicode"))
            disk = self.workspace / str(request.session) / "session.qcow2"
            if not disk.exists():
                image = Image(request.guest, "24.04" if request.guest == "ubuntu" else "11",
                              Path(self.leases.backing), disk_bytes=request.storage_bytes)
                disk = overlay(image, self.workspace, request.session)
            elif disk.is_symlink() or not disk.is_file():
                raise RuntimeError("Unexpected session disk")
            else:
                info = json.loads(subprocess.run(
                    ["qemu-img", "info", "-U", "--output=json", str(disk)],
                    check=True, capture_output=True, timeout=20).stdout)
                if (info.get("format") != "qcow2" or info.get("virtual-size") != request.storage_bytes
                        or info.get("full-backing-filename") != str(Path(self.leases.backing).resolve(strict=True))):
                    raise RuntimeError("Existing overlay does not match the staging lease")
            if seed is not None:
                target = disk.parent / "browser.iso"
                if target.is_symlink():
                    raise RuntimeError("Unexpected Ubuntu session seed")
                if target.exists():
                    with seed.open("rb") as source, target.open("rb") as existing:
                        if file_digest(source, "sha256").digest() != file_digest(existing, "sha256").digest():
                            raise RuntimeError("Ubuntu seed changed for an existing lease")
                else:
                    temporary = target.with_suffix(".new")
                    with seed.open("rb") as source, temporary.open("xb") as destination:
                        shutil.copyfileobj(source, destination)
                    temporary.replace(target)
            # start_or_reconcile must be idempotent for the same token and
            # return only after verifying the actual domain ownership.
            self.launcher.start_or_reconcile(domain, token, disk)
            self.leases.mark_running(request.session, token)
            return token

    def stop(self, session, token):
        with self._exclusive_session(session):
            if not self.leases.begin_cleanup(session, token):
                return True
            # Scope every action to the recorded lease. A False return keeps
            # the lease in cleaning for inspection or a later retry.
            if not self.launcher.cleanup_verified(session, token):
                return False
            self.leases.acknowledge_cleanup(session, token)
            return True


class WindowsWorker(StagingWorker):
    guest = "windows11"


class UbuntuWorker(StagingWorker):
    guest = "ubuntu"
