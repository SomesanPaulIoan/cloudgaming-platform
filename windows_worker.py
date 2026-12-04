"""Staging worker lifecycle shared by Ubuntu and Windows launchers."""
from contextlib import contextmanager
from dataclasses import replace
import fcntl
from hashlib import file_digest
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple
from uuid import UUID
from xml.etree import ElementTree as ET

from multi_vm import plan
from vm import Image, overlay
from windows_storage import attach_readonly_library, guard_rig, inspect_capacity, qcow_measure


class WindowsGameCloseTimeout(RuntimeError):
    """The verified GTA process did not close its own window."""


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
            token = self.leases.reserve(request, admit=self.admit)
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
            self._start_guest(domain, token, disk)
            self.leases.mark_running(request.session, token)
            return token

    def admit(self, requests):
        return inspect_capacity(self.workspace, requests)

    def stop(self, session, token):
        with self._exclusive_session(session):
            if not self.leases.begin_cleanup(session, token):
                return True
            # Scope every action to the recorded lease. A False return keeps
            # the lease in cleaning for inspection or a later retry.
            if not self._cleanup_guest(session, token):
                return False
            self.leases.acknowledge_cleanup(session, token)
            return True

    def _start_guest(self, domain, token, disk):
        self.launcher.start_or_reconcile(domain, token, disk)

    def _cleanup_guest(self, session, token):
        return self.launcher.cleanup_verified(session, token)


class WindowsSaveSeat(NamedTuple):
    script: str
    profiles: str
    state_directory: str
    endpoint: str
    build: str

    def args(self, action):
        return ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned", "-File", self.script,
                "-Action", action, "-ProfilesDirectory", self.profiles,
                "-SessionDirectory", self.state_directory,
                "-Endpoint", self.endpoint, "-Build", self.build]


class WindowsWorker(StagingWorker):
    guest = "windows11"

    def __init__(self, leases, launcher, *, library=None, save_seat=None, game_overlay_bytes=None,
                 authenticate_first=False):
        super().__init__(leases, launcher, library=library)
        self.save_seat = save_seat
        self.game_overlay_bytes = game_overlay_bytes
        self.authenticate_first = authenticate_first

    def admit(self, requests):
        report = super().admit(requests)
        if self.game_overlay_bytes is not None:
            limit = qcow_measure(self.game_overlay_bytes)
            remaining = 0
            for request in requests:
                overlay = self.workspace / str(request.session) / "game.qcow2"
                if overlay.is_symlink():
                    raise RuntimeError("Unexpected Windows game overlay")
                allocated = overlay.stat().st_blocks * 512 if overlay.exists() else 0
                remaining += max(0, limit - allocated)
            if remaining > report["headroom_bytes"]:
                raise RuntimeError("Insufficient physical space for writable Windows game overlays")
        return report

    def _receipt(self, session, action):
        return self.workspace / ".locks" / f"{session}.windows-{action}"

    def _run_save(self, session, token, action, *, allow_active_checkpoint=False):
        # The launcher verifies VM ownership and writes the short-lived grant
        # into the protected seat directory. Keep the grant out of argv.
        seat = self.save_seat(session, token)
        arguments = seat.args(action)
        if allow_active_checkpoint:
            if action != "Checkpoint":
                raise ValueError("An active game can only be checkpointed")
            arguments.append("-AllowActiveCheckpoint")
        payload = self.launcher.run_windows_powershell(session, token, arguments)
        receipt = json.loads(payload)
        valid = (receipt.get("status") == "RESTORED" and type(receipt.get("count")) is int
                 and 0 <= receipt["count"] <= 96) if action == "Restore" else (
                     receipt.get("status") == "NO_LOCAL_SAVE" or
                     (receipt.get("status") == "COMMITTED"
                      and str(UUID(receipt["id"])) == receipt["id"]))
        if not valid:
            raise RuntimeError(f"Unverified Windows save receipt for {action}")
        # A completed checkpoint can be reused if a later cleanup step fails,
        # even after the VM is down.
        with self._receipt(session, action).open("x") as output:
            output.write(f"{token}\n")
            output.flush()
            os.fsync(output.fileno())

    @staticmethod
    def _confirmed(path, token):
        if not path.exists():
            return False
        if path.read_text() != f"{token}\n":
            raise RuntimeError("Windows save receipt does not match the VM lease")
        return True

    def _start_guest(self, domain, token, disk):
        session = domain.request.session
        if self.save_seat is not None:
            self._receipt(session, "required").touch(mode=0o600)
        elif self._receipt(session, "required").exists():
            raise RuntimeError("Windows save seat was removed from an active lease")
        super()._start_guest(domain, token, disk)
        if session in getattr(getattr(self.launcher, "resources", None), "setup_leases", ()):
            self.launcher.start_windows_steam(session, token)
            return
        if self.save_seat is not None:
            if not self._confirmed(self._receipt(session, "Restore"), token):
                self._run_save(session, token, "Restore")
            if self.authenticate_first:
                self.launcher.start_windows_steam(session, token)
            else:
                self.launcher.start_windows_game(session, token)

    def _cleanup_guest(self, session, token):
        resources = getattr(self.launcher, "resources", None)
        if session in getattr(resources, "setup_leases", ()):
            self.launcher.revoke_windows_stream_and_stop_game(session, token)
        elif self._receipt(session, "required").exists():
            if self.save_seat is None:
                raise RuntimeError("Windows save seat was removed from an active lease")
            if not self._confirmed(self._receipt(session, "Checkpoint"), token):
                restored = self._confirmed(self._receipt(session, "Restore"), token)
                close_timed_out = False
                try:
                    self.launcher.revoke_windows_stream_and_stop_game(session, token)
                except WindowsGameCloseTimeout:
                    if not restored or session not in getattr(resources, "profile_leases", ()):
                        raise
                    close_timed_out = True
                    # The verified profile survives Windows shutdown. Commit a
                    # stable checkpoint before asking the OS to close the game.
                if restored:
                    self._run_save(session, token, "Checkpoint", allow_active_checkpoint=close_timed_out)
        return super()._cleanup_guest(session, token)


class UbuntuWorker(StagingWorker):
    guest = "ubuntu"
