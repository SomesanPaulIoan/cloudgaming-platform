"""Fence the miner and profile handoff on a Windows VM that stays running."""
from contextlib import contextmanager
import fcntl
import json
import logging
import os
from pathlib import Path
import re
from time import monotonic, sleep
from uuid import UUID

from windows_interactive import launch_receipt
from windows_save_qga import POWERSHELL, powershell, ready_agent

LOG = logging.getLogger(__name__)


class WindowsHandoffCancelled(RuntimeError):
    """The miner recovered before any customer resources were attached."""


class WindowsWarmSeat:
    def __init__(self, state_dir, agent_path, gpu_uuid, verify_owner, wait_for_share=None, *, idle_username=None):
        if not re.fullmatch(r"GPU-[0-9a-fA-F-]{36}", gpu_uuid):
            raise ValueError("Expected the dedicated NVIDIA GPU UUID")
        if idle_username is not None and not re.fullmatch(r"pcg-[a-z0-9]{1,16}", idle_username):
            raise ValueError("Expected a limited interactive idle account")
        if wait_for_share is None and idle_username is None:
            raise ValueError("Expected interactive mining or an existing share verifier")
        self.state_dir = Path(state_dir).resolve(strict=True)
        owner = self.state_dir.stat()
        if owner.st_uid != os.geteuid() or owner.st_mode & 0o077:
            raise ValueError("The warm seat state directory must be private")
        self.agent_path = agent_path
        self.gpu_uuid = gpu_uuid
        self.verify_owner = verify_owner
        self.idle_username = idle_username
        self.wait_for_share = self._wait_for_share if wait_for_share is None else wait_for_share
        self.state_path = self.state_dir / "handoff.json"

    def _record(self, state):
        temporary = self.state_dir / "handoff.pending"
        with temporary.open("x") as stream:
            json.dump(state, stream)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(self.state_path)
        fd = os.open(self.state_dir, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _miner_receipt(self, action, session, revision):
        self.verify_owner()
        idle = f"-IdleUser '{self.idle_username}'" if self.idle_username else ""
        command = rf"""
$ErrorActionPreference='Stop'
& 'C:\ProgramData\CloudGamingV2\Control-QAPearlSeat.ps1' -Action {action} -Session '{session}' -Revision {revision} -GpuUuid '{self.gpu_uuid}' -IdleMemoryMaxMiB 512 {idle}
"""
        with ready_agent(self.agent_path, timeout=15) as send:
            if self.idle_username is not None and action == "Resume":
                # Defender and per-user console startup can delay the wrapper
                # beyond the in-guest 45 second process wait. Keep this above
                # the observed cold-start tail so a successfully started miner
                # is not reported as a failed handoff.
                output = launch_receipt(send, command, timeout=240)
            else:
                output = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                    "RemoteSigned", "-Command", command], timeout=110)
        receipt = json.loads(output)
        if receipt.get("revision") != revision:
            raise RuntimeError("The Windows mining receipt belongs to another operation")
        return receipt

    def _current_pearl_fence(self):
        """Read the durable in-guest fence so a reboot can advance its revision."""
        self.verify_owner()
        with ready_agent(self.agent_path, timeout=30) as send:
            output = powershell(send, [
                "-NoProfile", "-NonInteractive", "-Command",
                "$p='C:\\ProgramData\\CloudGamingV2\\pearl-seat-fence.json';"
                "if(Test-Path -LiteralPath $p){Get-Content -LiteralPath $p -Raw}else{'{}'}",
            ], timeout=20)
        try:
            state = json.loads(output.lstrip("\ufeff").strip())
        except (TypeError, ValueError):
            raise RuntimeError("The Windows Pearl fence is invalid") from None
        if not state:
            return None
        revision = state.get("revision")
        action = state.get("action")
        session = state.get("session")
        if (type(revision) is not int or revision < 1
                or action not in ("Quiesce", "Resume")
                or not isinstance(session, str)):
            raise RuntimeError("The Windows Pearl fence is invalid")
        try:
            UUID(session)
        except (ValueError, TypeError, AttributeError):
            raise RuntimeError("The Windows Pearl fence is invalid") from None
        return state

    def _miner(self, action, session, revision):
        expected = "GPU_QUIESCED" if action == "Quiesce" else "MINER_PROCESS_OBSERVED"
        try:
            receipt = self._miner_receipt(action, session, revision)
        except TimeoutError:
            if action != "Quiesce":
                raise
            # The guest fences Quiesce by session and revision. Reuse that
            # identity so a lost response cannot advance the handoff.
            LOG.warning("Pearl quiesce response timed out for %s; retrying the same request", session)
            sleep(5)
            receipt = self._miner_receipt(action, session, revision)
        if receipt.get("outcome") != expected:
            raise RuntimeError(f"Windows did not confirm miner {action.lower()}")

    def _wait_for_share(self, session, revision):
        started = monotonic()
        deadline = started + 480
        late_share_logged = False
        while monotonic() < deadline:
            receipt = self._miner_receipt("CheckShare", session, revision)
            outcome = receipt.get("outcome")
            if outcome == "MINER_SHARE_ACCEPTED":
                return True
            if outcome == "MINER_STOPPED":
                reason = receipt.get("reason")
                if not isinstance(reason, str) or not re.fullmatch(r"[a-zA-Z0-9_:\-]{1,70}", reason):
                    reason = "unknown"
                raise RuntimeError(f"The interactive Pearl process exited before a share was accepted ({reason})")
            if outcome != "MINER_SHARE_PENDING":
                raise RuntimeError("Unverified Windows mining share status")
            if not late_share_logged and monotonic() - started >= 180:
                LOG.warning("Pearl is still waiting for a fresh accepted share for %s", session)
                late_share_logged = True
            sleep(5)
        return False

    def idle(self):
        if not self.state_path.is_file():
            return False
        state = json.loads(self.state_path.read_text())
        # A running, fenced miner does not reduce commercial game capacity.
        # The next checkout safely quiesces it before attaching a customer
        # profile. Treating "mining" as busy caused healthy gaming slots to
        # disappear from the catalog while they waited for a pool share.
        return (state.get("phase") in ("idle", "mining")
                and type(state.get("revision")) is int)

    def reconcile(self):
        """Advance post-lease mining without blocking session finalization."""
        lock = self.state_dir / "handoff.lock"
        with lock.open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            if not self.state_path.exists():
                return False
            state = json.loads(self.state_path.read_text())
            phase = state.get("phase")
            revision = state.get("revision")
            if type(revision) is not int or revision < 1:
                raise RuntimeError("The warm seat has an invalid handoff revision")
            if phase == "idle":
                return True
            session = state.get("session")
            try:
                session = UUID(session)
            except (ValueError, TypeError, AttributeError):
                raise RuntimeError("The warm seat has an invalid mining session") from None
            if phase == "resuming":
                self._miner("Resume", session, revision)
                self._record({"revision": revision, "session": str(session), "phase": "mining"})
                return False
            if phase != "mining":
                return False
            receipt = self._miner_receipt("CheckShare", session, revision)
            outcome = receipt.get("outcome")
            if outcome == "MINER_SHARE_ACCEPTED":
                self._record({"revision": revision, "phase": "idle"})
                return True
            if outcome == "MINER_STOPPED":
                reason = receipt.get("reason")
                if not isinstance(reason, str) or not re.fullmatch(r"[a-zA-Z0-9_:\-]{1,70}", reason):
                    reason = "unknown"
                raise RuntimeError(
                    f"The interactive Pearl process exited before a share was accepted ({reason})")
            if outcome != "MINER_SHARE_PENDING":
                raise RuntimeError("Unverified Windows mining share status")
            return False

    def start_idle(self, operation, revision):
        """Start the miner on a newly provisioned VM with no customer volume."""
        if not isinstance(operation, UUID) or type(revision) is not int or revision < 1:
            raise ValueError("Expected a valid seat operation and revision")
        with (self.state_dir / "handoff.lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if self.state_path.exists():
                raise RuntimeError("The warm seat already has a handoff record")
            fence = self._current_pearl_fence()
            if fence is not None:
                revision = max(revision, fence["revision"] + 1)
            self._resume(operation, revision, require_share=False)

    def _resume(self, operation, revision, *, require_share=True):
        self._record({"revision": revision, "session": str(operation), "phase": "resuming"})
        self._miner("Resume", operation, revision)
        if require_share and self.wait_for_share(operation, revision) is not True:
            raise RuntimeError("The miner has not confirmed a new pool share")
        self._record({"revision": revision, "phase": "idle"})

    @contextmanager
    def checkout(self, session, volume, username, cleanup, *, enroll=None, after_detach=None):
        """Yield an isolated volume. Cleanup must revoke access, save and log off."""
        if not isinstance(session, UUID):
            raise ValueError("Expected a catalog lease UUID")
        lock = self.state_dir / "handoff.lock"
        with lock.open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
            if (state.get("phase") not in ("idle", "mining")
                    or type(state.get("revision")) is not int):
                raise RuntimeError("The warm seat is not certified idle")
            revision = state["revision"] + 1
            owned = {"revision": revision, "session": str(session), "phase": "preparing"}
            self._record(owned)
            try:
                self._miner("Quiesce", session, revision)
            except TimeoutError:
                self._resume(session, revision + 1, require_share=False)
                raise WindowsHandoffCancelled("Pearl did not confirm GPU release") from None
            if enroll is not None:
                enroll()
            volume.attach()
            volume.activate(username)
            self._record({**owned, "phase": "leased"})
            try:
                yield
            finally:
                self._record({**owned, "phase": "cleaning"})
                if cleanup() is not True:
                    raise RuntimeError("The previous Windows user has not been cleaned")
                volume.detach()
                # Session completion must not wait for mining. The worker will
                # start and certify Pearl on its next idle loop.
                self._record({"revision": revision + 1, "session": str(session),
                              "phase": "resuming"})
                if after_detach is not None:
                    after_detach()
