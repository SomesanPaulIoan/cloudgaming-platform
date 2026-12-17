"""Bind a catalog lease to an already-running Windows seat and its network."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import stat
import subprocess
from time import monotonic, sleep
from uuid import UUID

from staging_qemu import QemuLauncher
from windows_lease_network import WindowsLeaseNetwork
from windows_save_qga import WindowsSaveQga, powershell, ready_agent
from windows_sender import WindowsSender
from windows_games import CATALOG_APP_IDS


LOG = logging.getLogger(__name__)


class WindowsWarmLibrary:
    """Hotplug exactly one verified game image into a permanent Windows seat."""

    def __init__(self, qmp_path, agent_path, base, *, app_id, writable, workspace,
                 bus, qemu_uid, qemu_gid, verify_owner, backing_library=None,
                 backing_sha256=None, qmp=QemuLauncher.qmp, node=None, device=None,
                 serial=None, persistent=False):
        if app_id not in CATALOG_APP_IDS:
            raise ValueError("Unsupported warm Windows title")
        base = Path(base)
        metadata = base.lstat()
        if (not stat.S_ISREG(metadata.st_mode) or base.is_symlink()
                or metadata.st_mode & 0o222):
            raise ValueError("Expected an immutable game library")
        details = json.loads(subprocess.check_output(
            ["qemu-img", "info", "--output=json", str(base)], timeout=20))
        specific = details.get("format-specific", {}).get("data", {})
        backing_name = details.get("backing-filename")
        if ((backing_library is None) != (backing_sha256 is None)
                or backing_name and backing_library is None):
            raise ValueError("Expected one approved backing for the game delta")
        if backing_library is not None:
            approved = Path(backing_library).resolve(strict=True)
            if (not backing_name or Path(backing_name).resolve(strict=True) != approved
                    or not re.fullmatch(r"[a-fA-F0-9]{64}", backing_sha256)
                    or not approved.is_file()):
                raise ValueError("Unexpected game delta backing")
            backing_details = json.loads(subprocess.check_output(
                ["qemu-img", "info", "--output=json", str(approved)], timeout=20))
            backing_specific = backing_details.get(
                "format-specific", {}).get("data", {})
            if (backing_details.get("format") != "qcow2"
                    or backing_details.get("backing-filename")
                    or backing_specific.get("data-file")
                    or backing_specific.get("corrupt")):
                raise ValueError("Expected a standalone approved game base")
        if (details.get("format") != "qcow2"
                or specific.get("data-file") or details.get("encrypted")
                or details.get("snapshots") or specific.get("corrupt")):
            raise ValueError("Expected an immutable game library or approved delta")
        self.base = base.resolve(strict=True)
        self.app_id = app_id
        self.writable = writable
        self.workspace = Path(workspace)
        self.qmp_path = qmp_path
        self.agent_path = agent_path
        self.nvme = isinstance(bus, str) and bus.startswith("warm-")
        self.bus = bus
        self.qemu_uid = qemu_uid
        self.qemu_gid = qemu_gid
        self.verify_owner = verify_owner
        self.qmp = qmp
        self.node = node or "pcg-warm-game"
        self.device = device or ("pcg-warm-game-ctrl" if self.nvme else "pcg-warm-game-usb")
        self.serial = serial or "pcg-games"
        if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,31}", self.node)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,31}", self.device)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,31}", self.serial)
                or type(persistent) is not bool):
            raise ValueError("Invalid warm Windows library device identity")
        self.persistent = persistent
        self.overlay = None
        self.attached = False
        if writable:
            directory = self.workspace / ("developer-games" if persistent else "warm-games")
            directory.mkdir(mode=0o700, exist_ok=True)
            directory.chmod(0o750)
            if os.geteuid() == 0:
                os.chown(directory, 0, self.qemu_gid)
            metadata = directory.lstat()
            if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid()
                    or metadata.st_mode & 0o027):
                raise RuntimeError("Unexpected warm game overlay directory")
            self.overlay = directory / (
                f"{self.serial}-{base.name}.qcow2" if persistent else
                f"{base.name}.{id(self):x}.qcow2")
            if persistent and self.overlay.exists():
                metadata = self.overlay.lstat()
                if (not stat.S_ISREG(metadata.st_mode) or self.overlay.is_symlink()
                        or metadata.st_uid != self.qemu_uid or metadata.st_mode & 0o077):
                    raise RuntimeError("Unexpected persistent developer game overlay")
                current = json.loads(subprocess.check_output(
                    ["qemu-img", "info", "--output=json", str(self.overlay)], timeout=20))
                if (current.get("format") != "qcow2"
                        or current.get("full-backing-filename") != str(self.base)
                        or current.get("virtual-size") != details["virtual-size"]):
                    raise RuntimeError("Persistent developer game overlay changed backing")
            else:
                subprocess.run(
                    ["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2",
                     "-b", str(self.base), str(self.overlay), str(details["virtual-size"])],
                    check=True, timeout=20)
                os.chown(self.overlay, self.qemu_uid, self.qemu_gid)
                self.overlay.chmod(0o600)
        self.image = self.overlay or self.base

    def attach(self):
        self.verify_owner()
        if self.attached:
            raise RuntimeError("Warm game library is already attached")
        options = {
            "driver": "qcow2", "node-name": self.node,
            "file": {"driver": "file", "filename": str(self.image)},
        }
        if not self.writable:
            options["read-only"] = True
        self.qmp(self.qmp_path, "blockdev-add", options)
        try:
            if self.nvme:
                self.qmp(self.qmp_path, "device_add", {
                    "driver": "nvme", "id": self.device, "bus": self.bus,
                    "serial": self.serial, "drive": self.node,
                })
            else:
                self.qmp(self.qmp_path, "device_add", {
                    "driver": "usb-storage", "id": self.device, "drive": self.node,
                    "bus": self.bus, "serial": self.serial, "removable": True,
                })
        except RuntimeError:
            try:
                self.qmp(self.qmp_path, "blockdev-del", {"node-name": self.node})
            except RuntimeError as cleanup:
                raise RuntimeError("Game library attachment requires reconciliation") from cleanup
            raise
        self.attached = True

    def _retire_overlay(self):
        if self.overlay is not None and not getattr(self, "persistent", False):
            self.overlay.unlink(missing_ok=True)
            try:
                self.overlay.parent.rmdir()
            except OSError:
                pass

    def _fast_detach(self):
        """Retire an unused disposable library without waiting on storage PnP."""
        self.qmp(self.qmp_path, "device_del", {"id": self.device})
        # The overlay is disposable and the guest process is already stopped.
        # Give QMP a short opportunity to release the block node before asking
        # Windows to take the disk offline. A long wait here dominated cleanup.
        deadline = monotonic() + 3
        while monotonic() < deadline:
            try:
                self.qmp(self.qmp_path, "blockdev-del", {"node-name": self.node})
                LOG.info("Warm game library detached by QMP after device retirement")
                self.attached = False
                return True
            except RuntimeError as error:
                if "in use" not in str(error).lower():
                    raise
                sleep(0.25)
        return False

    def detach(self):
        self.verify_owner()
        if not self.attached:
            self._retire_overlay()
            return
        if not self.nvme and self._fast_detach():
            self._retire_overlay()
            return
        LOG.info("Warm game library requires a guest storage-offline transition")
        with ready_agent(self.agent_path, timeout=60) as send:
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", rf"""
$ErrorActionPreference='Stop'
$disks = @(Get-Disk | Where-Object {{
    $_.SerialNumber -and (
        $_.SerialNumber.Trim() -ceq '{self.serial}' -or
        ($_.BusType -eq 'NVMe' -and $_.SerialNumber.Trim().StartsWith('{self.serial}')))
}})
if ($disks.Count -gt 1) {{ throw 'Ambiguous warm game library' }}
if ($disks.Count -eq 0) {{
    'WARM_GAME_ABSENT'
}} else {{
    $disk = $disks[0]
    $usb = $disk.BusType -eq 'USB' -and $disk.Model.Trim() -eq 'QEMU HARDDISK'
    $nvme = $disk.BusType -eq 'NVMe' -and $disk.Model -eq 'QEMU NVMe Ctrl'
    if (!($usb -or $nvme) -or $disk.IsBoot -or $disk.IsSystem) {{
        throw 'Unexpected warm game disk identity'
    }}
    foreach ($partition in @(Get-Partition -DiskNumber $disk.Number)) {{
        if ($partition.DriveLetter) {{
            try {{
                Remove-PartitionAccessPath -InputObject $partition `
                    -DriveLetter $partition.DriveLetter -ErrorAction Stop
            }} catch {{
                & mountvol.exe ($partition.DriveLetter + ':') /P | Out-Null
            }}
        }}
    }}
    Update-HostStorageCache
    if (!$disk.IsOffline) {{
        try {{ Set-Disk -Number $disk.Number -IsOffline $true }}
        catch {{ }}
    }}
    if ((Get-Disk -Number $disk.Number).IsOffline) {{
        'WARM_GAME_OFFLINE'
    }} else {{
        'WARM_GAME_ONLINE'
    }}
}}
"""], timeout=30)
        if result not in {"WARM_GAME_ABSENT", "WARM_GAME_OFFLINE", "WARM_GAME_ONLINE"}:
            raise RuntimeError("Windows did not identify the warm game disk for ejection")
        if result == "WARM_GAME_ONLINE":
            raise RuntimeError("Windows did not take the warm game disk offline")
        # NVMe unplug is completed asynchronously by Windows after the guest
        # marks the disposable disk offline. The previous 15 second window was
        # shorter than some storage-PnP transitions and failed worker startup
        # even though the disk was already offline and safe to retire.
        if self.nvme and result != "WARM_GAME_ABSENT":
            self.qmp(self.qmp_path, "device_del", {"id": self.device})
        deadline = monotonic() + 60
        last_error = None
        while monotonic() < deadline:
            try:
                self.qmp(self.qmp_path, "blockdev-del", {"node-name": self.node})
                break
            except RuntimeError as error:
                if "in use" not in str(error).lower():
                    raise
                last_error = str(error)[:240]
                sleep(0.25)
        else:
            detail = f": {last_error}" if last_error else ""
            raise TimeoutError(f"QEMU still retains the warm game disk{detail}")
        self.attached = False
        with ready_agent(self.agent_path, timeout=60) as send:
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", rf"""
$ErrorActionPreference='Stop'
for ($attempt = 0; $attempt -lt 20; $attempt++) {{
    $remaining = @(Get-Disk | Where-Object {{
        $_.SerialNumber -and $_.SerialNumber.Trim() -ceq '{self.serial}'
    }})
    if ($remaining.Count -eq 0) {{ 'WARM_GAME_REMOVED'; break }}
    Start-Sleep -Milliseconds 250
}}
"""], timeout=15)
        if result != "WARM_GAME_REMOVED":
            raise RuntimeError("Windows still exposes the ejected warm game disk")
        self._retire_overlay()


class WindowsWarmRuntime:
    def __init__(self, runtime, seat, profiles, guest, subnet, save_upstream, *,
                 profile_bus, library_bus, games, qemu_uid, qemu_gid, verify_owner,
                 idle_username, username, ice_port_range=None,
                 portable_login_reboot=False, repair_portable_profile=False,
                 steam_local_vdf=None, native_steam=False, developer_libraries=None,
                 developer_workspace=None, developer_profile_account=9999999):
        self.runtime = runtime
        self.seat = seat
        self.profiles = profiles
        self.guest = guest
        self.idle_username = idle_username
        self.username = username
        self.portable_login_reboot = portable_login_reboot
        self.repair_portable_profile = repair_portable_profile
        self.steam_local_vdf = steam_local_vdf
        self.native_steam = native_steam
        self.ice_port_range = ice_port_range
        self.subnet = subnet
        self.save_upstream = save_upstream
        self.profile_bus = profile_bus
        self.library_bus = library_bus
        self.games = games
        self.qemu_uid, self.qemu_gid = qemu_uid, qemu_gid
        self.verify_owner = verify_owner
        self.developer_libraries = tuple(developer_libraries or ())
        self.developer_workspace = (
            Path(developer_workspace).resolve(strict=True)
            if developer_workspace is not None else None)
        self.developer_profile_account = developer_profile_account
        self.active_session = None
        self.prewarm_library = None
        self._license_health = None
        self._license_health_at = 0.0

    def health(self, *, max_age=60):
        """Return cached, non-secret guest licensing health for scheduling."""
        now = monotonic()
        if (self._license_health is not None
                and now - self._license_health_at < max_age):
            return dict(self._license_health)
        self.verify_owner()
        try:
            with ready_agent(self.runtime.sockets / "agent.sock", timeout=15) as send:
                raw = powershell(send, ["-NoProfile", "-NonInteractive",
                    "-ExecutionPolicy", "RemoteSigned", "-Command", r"""
$ErrorActionPreference = 'Stop'
$products = @(Get-CimInstance SoftwareLicensingProduct -Filter (
    "ApplicationID = '55c92734-d682-4d71-983e-d6ec3f16059f'"
) | Where-Object { $_.PartialProductKey })
if ($products.Count -ne 1) {
    [pscustomobject]@{
        code = 'WINDOWS_LICENSE_AMBIGUOUS'
        edition = $null
        status = $null
        grace_minutes = $null
    } | ConvertTo-Json -Compress
    return
}
$product = $products[0]
$code = if ($product.Name -match 'Evaluation') {
    'WINDOWS_LICENSE_EVALUATION'
} elseif ($product.LicenseStatus -ne 1) {
    'WINDOWS_LICENSE_INACTIVE'
} else {
    'WINDOWS_LICENSE_READY'
}
[pscustomobject]@{
    code = $code
    edition = [string]$product.Name
    status = [int]$product.LicenseStatus
    grace_minutes = [int]$product.GracePeriodRemaining
} | ConvertTo-Json -Compress
"""], timeout=25)
            record = json.loads(raw)
            code = record.get("code")
            if not isinstance(code, str) or not re.fullmatch(
                    r"WINDOWS_LICENSE_(?:READY|EVALUATION|INACTIVE|AMBIGUOUS)", code):
                raise ValueError("Invalid Windows licensing receipt")
            edition = record.get("edition")
            if edition is not None and (
                    not isinstance(edition, str) or len(edition) > 160):
                raise ValueError("Invalid Windows edition name")
            status = record.get("status")
            grace = record.get("grace_minutes")
            if status is not None and type(status) is not int:
                raise ValueError("Invalid Windows licensing status")
            if grace is not None and (type(grace) is not int or grace < 0):
                raise ValueError("Invalid Windows licensing grace")
            licensed = code == "WINDOWS_LICENSE_READY"
            professional = (
                isinstance(edition, str)
                and "professional edition" in edition.casefold()
            )
            # Commercial Windows 11 Pro remains operational while activation is
            # handled separately. Evaluation and ambiguous editions stay fenced.
            operational = licensed or (code == "WINDOWS_LICENSE_INACTIVE" and professional)
            health = {
                "ok": operational,
                "code": code,
                "edition": edition,
                "status": status,
                "grace_minutes": grace,
                "licensed": licensed,
                "activation_required": not licensed and operational,
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }
        except Exception as error:
            LOG.warning("Windows licensing probe failed: %s", type(error).__name__)
            health = {
                "ok": False,
                "code": "WINDOWS_LICENSE_PROBE_UNAVAILABLE",
                "edition": None,
                "status": None,
                "grace_minutes": None,
                "licensed": False,
                "activation_required": False,
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }
        self._license_health = health
        self._license_health_at = now
        return dict(health)

    def lease(self, session, account, setup, app_id, *, synthetic=False):
        if not isinstance(session, UUID) or self.active_session is not None:
            raise RuntimeError("Expected one lease on the warm Windows VM")
        self.verify_owner()
        username = self.guest.username(account)
        if type(account) is not int or account < 1:
            raise ValueError("Expected an authorized catalog account ID")
        if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", username) or username != self.username:
            raise RuntimeError("The Windows customer seat identity is invalid")
        volume = self.profiles.volume(account, self.runtime.sockets / "qmp.sock",
            self.runtime.sockets / "agent.sock", bus=self.profile_bus, verify_owner=self.verify_owner)
        library = None
        if not setup and not synthetic:
            if app_id not in self.games:
                raise ValueError("Unsupported warm Windows catalog title")
            spec = self.games[app_id]
            if (self.prewarm_library is not None
                    and self.prewarm_library.app_id == app_id):
                library = self.prewarm_library
                self.prewarm_library = None
            else:
                if self.prewarm_library is not None:
                    self.prewarm_library.detach()
                    self.prewarm_library = None
                library = WindowsWarmLibrary(
                    self.runtime.sockets / "qmp.sock",
                    self.runtime.sockets / "agent.sock",
                    # Windows may update NTFS metadata while mounting even when
                    # gameplay should not modify the approved library. Keep the
                    # base immutable and discard a disposable writable overlay.
                    spec["library"], app_id=app_id, writable=True,
                    workspace=self.runtime.directory,
                    bus=self.library_bus, qemu_uid=self.qemu_uid, qemu_gid=self.qemu_gid,
                    verify_owner=self.verify_owner,
                    backing_library=spec.get("backing_library"),
                    backing_sha256=spec.get("backing_sha256"))
        return WindowsWarmLease(self, session, account, username, volume, setup,
                                app_id, library)

    def lease_developer(self, session, username):
        """Reserve the dedicated admin desktop without a commercial account."""
        if (not isinstance(session, UUID) or self.active_session is not None
                or username != "pcg-dev"):
            raise RuntimeError("Expected one exclusive developer desktop lease")
        self.verify_owner()
        if not self.developer_libraries or self.developer_workspace is None:
            raise RuntimeError("Developer game libraries are not configured")
        volume = self.profiles.volume(
            self.developer_profile_account,
            self.runtime.sockets / "qmp.sock",
            self.runtime.sockets / "agent.sock",
            bus=self.profile_bus,
            verify_owner=self.verify_owner)
        libraries = []
        for spec in self.developer_libraries:
            libraries.append(WindowsWarmLibrary(
                self.runtime.sockets / "qmp.sock",
                self.runtime.sockets / "agent.sock",
                spec["library"], app_id=spec["app_id"], writable=True,
                workspace=self.developer_workspace, bus=spec["bus"],
                qemu_uid=self.qemu_uid, qemu_gid=self.qemu_gid,
                verify_owner=self.verify_owner, node=spec["node"],
                device=spec["device"], serial=spec["serial"], persistent=True))
        return WindowsWarmLease(
            self, session, self.developer_profile_account, username, volume,
            True, 3240220, None, developer=True, libraries=libraries)


class WindowsWarmLease:
    def __init__(self, host, session, account, username, volume, setup, app_id, library,
                 *, developer=False, libraries=None):
        self.host = host
        self.session = session
        self.account = account
        self.username = username
        self.volume = volume
        self.setup = setup
        self.app_id = app_id
        self.library = library
        self.developer = developer
        self.libraries = list(libraries or ())
        self.scope = ExitStack()
        self.guest_started = False
        self.library_attached = False
        self.libraries_attached = False
        self.profile_bound = False
        self.console_switch_started = False
        self.steam_selected = False
        self.sender = None
        self.pattern_sender = None

    def _owns_network(self, session):
        self.host.verify_owner()
        return session == self.session and self.host.active_session == session

    def enroll(self):
        if self.host.guest.enroll_account(self.account, self.volume.seat_password()):
            # Complete first-logon shell setup locally with no customer
            # volume, game process, or capture in the guest.
            self.volume.switch_console(self.host.idle_username, self.username, portable_target=False)
            self.volume.verify_user_profile(self.username, portable=False)
            self.volume.switch_console(self.username, self.host.idle_username, portable_target=False)

    def prepare(self):
        host = self.host
        started = monotonic()
        host.verify_owner()
        if host.active_session is not None:
            raise RuntimeError("The warm Windows network still has an owner")
        host.active_session = self.session
        network = WindowsLeaseNetwork(host.runtime, self.session, verify_warm_lease=self._owns_network)
        network.prepare()
        network_ready = monotonic()
        self.scope.enter_context(network.saves(host.save_upstream))
        # The game overlay and encrypted profile are independent QEMU devices.
        # Retire their setup latency in parallel while preserving ownership
        # flags even if one side fails and the other completes.
        with ThreadPoolExecutor(max_workers=2) as parallel:
            def attach_library():
                if getattr(self.library, "attached", False) is not True:
                    self.library.attach()
                self.library_attached = True

            def bind_profile():
                if getattr(host, "repair_portable_profile", False) and not self.setup:
                    self.volume.repair_portable_profile(self.username)
                self.volume.bind_user_profile(self.username, bind=True)
                self.profile_bound = True

            library_attach = parallel.submit(attach_library) if self.library is not None else None
            profile_bind = parallel.submit(bind_profile)
            if library_attach is not None:
                library_attach.result()
            profile_bind.result()
        library_ready = profile_ready = monotonic()
        steam_local_vdf = getattr(host, "steam_local_vdf", None)
        if steam_local_vdf is not None:
            content = steam_local_vdf.read_bytes()
            with ready_agent(host.runtime.sockets / "agent.sock", timeout=30) as send:
                powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
                    r"[IO.Directory]::CreateDirectory('P:\Profile\Windows\AppData\Local\Steam') | Out-Null"])
                WindowsSaveQga._write(
                    send,
                    r"P:\Profile\Windows\AppData\Local\Steam\local.vdf",
                    content,
                )
        self.console_switch_started = True
        self.volume.switch_console(
            host.idle_username, self.username, portable_target=True,
            reboot=getattr(host, "portable_login_reboot", False))
        self.volume.verify_user_profile(self.username, portable=True)
        console_ready = monotonic()
        self.steam_selected = True
        if not getattr(self.host, "native_steam", False):
            self.volume.set_portable_steam(enabled=True, username=self.username)
        steam_selected = monotonic()
        # Treat partial guest activation as requiring cleanup.
        self.guest_started = True
        try:
            guest_ready = host.guest.prepare(self.session, self.account, self.username,
                                             self.setup, self.app_id)
            if guest_ready is not True:
                raise RuntimeError("Windows did not confirm the isolated customer login")
        finally:
            LOG.info(
                "Warm lease %s timings: network=%.2fs library=%.2fs profile=%.2fs "
                "console=%.2fs steam-selection=%.2fs guest=%.2fs total=%.2fs",
                self.session, network_ready - started, library_ready - network_ready,
                profile_ready - library_ready, console_ready - profile_ready,
                steam_selected - console_ready, monotonic() - steam_selected,
                monotonic() - started)
        self.volume.verify_user_profile(self.username, portable=True)
        ice_port_range = getattr(host, "ice_port_range", None)
        if not isinstance(ice_port_range, tuple):
            ice_port_range = None
        self.sender = WindowsSender(
            host.runtime, self.username, host.subnet, app_id=self.app_id,
            ice_port_range=ice_port_range)
        return self.sender, network

    def prepare_pattern(self):
        """Bind the portable profile without mounting or launching a game."""
        host = self.host
        started = monotonic()
        host.verify_owner()
        if host.active_session is not None or self.library is not None:
            raise RuntimeError("The synthetic warm lease has another owner")
        host.active_session = self.session
        network = WindowsLeaseNetwork(host.runtime, self.session, verify_warm_lease=self._owns_network)
        network.prepare()
        network_ready = monotonic()
        self.scope.enter_context(network.saves(host.save_upstream))
        self.volume.bind_user_profile(self.username, bind=True)
        self.profile_bound = True
        profile_ready = monotonic()
        self.console_switch_started = True
        self.volume.switch_console(
            host.idle_username, self.username, portable_target=True,
            reboot=getattr(host, "portable_login_reboot", False))
        self.volume.verify_user_profile(self.username, portable=True)
        console_ready = monotonic()
        self.pattern_sender = host.guest.prepare_pattern(
            self.session, self.account, self.username, self.app_id,
            getattr(host, "ice_port_range", None))
        LOG.info(
            "Warm synthetic lease %s timings: network=%.2fs profile=%.2fs "
            "console=%.2fs guest=%.2fs total=%.2fs",
            self.session, network_ready - started, profile_ready - network_ready,
            console_ready - profile_ready, monotonic() - console_ready,
            monotonic() - started)
        return self.pattern_sender, network

    def prepare_developer(self):
        """Bind the persistent admin profile and all verified game libraries."""
        host = self.host
        started = monotonic()
        if not self.developer or self.library is not None or not self.libraries:
            raise RuntimeError("Expected the dedicated developer desktop lease")
        host.verify_owner()
        if host.active_session is not None:
            raise RuntimeError("The developer Windows seat already has an owner")
        host.active_session = self.session
        network = WindowsLeaseNetwork(
            host.runtime, self.session, verify_warm_lease=self._owns_network)
        network.prepare()
        network_ready = monotonic()
        # QEMU exposes one QMP command client at a time. Keep the profile
        # mount concurrent on QGA, but attach the multiple developer NVMe
        # libraries serially so two threads never race for the QMP socket.
        with ThreadPoolExecutor(max_workers=2) as parallel:
            profile_bind = parallel.submit(
                self.volume.bind_user_profile, self.username, bind=True, admin=True)
            for item in self.libraries:
                if getattr(item, "attached", False) is not True:
                    item.attach()
            profile_bind.result()
        self.libraries_attached = True
        self.profile_bound = True
        libraries_ready = monotonic()
        self.console_switch_started = True
        self.volume.switch_console(
            host.idle_username, self.username, portable_target=True,
            developer_target=True)
        self.volume.verify_user_profile(self.username, portable=True)
        console_ready = monotonic()
        self.guest_started = True
        try:
            prepared = host.guest.prepare_developer(self.session, self.username, self)
            if prepared is not True:
                raise RuntimeError("Windows did not confirm the developer desktop")
        finally:
            LOG.info(
                "Developer lease %s timings: network=%.2fs libraries=%.2fs "
                "console=%.2fs guest=%.2fs total=%.2fs",
                self.session, network_ready - started, libraries_ready - network_ready,
                console_ready - libraries_ready, monotonic() - console_ready,
                monotonic() - started)
        self.volume.verify_user_profile(self.username, portable=True)
        self.sender = WindowsSender(
            host.runtime, self.username, host.subnet, app_id=self.app_id,
            ice_port_range=getattr(host, "ice_port_range", None),
            developer=True)
        return self.sender, network

    def launch_game(self):
        if not self._owns_network(self.session):
            raise RuntimeError("The Windows lease is no longer active")
        return self.host.guest.launch_game(self.session, self.username, self.app_id)

    def reboot(self):
        if not self.developer or not self._owns_network(self.session):
            raise RuntimeError("The Windows lease cannot be rebooted in this mode")
        return self.host.guest.reboot_developer(self.session)

    def cleanup(self):
        host = self.host
        host.verify_owner()
        if host.active_session not in (None, self.session):
            raise RuntimeError("The warm Windows network has another owner")
        started = monotonic()
        if self.developer:
            if self.guest_started and host.guest.cleanup_developer(
                    self.session, self.username) is not True:
                return False
            if self.console_switch_started:
                self.volume.switch_console(
                    self.username, host.idle_username, portable_target=False,
                    developer_source=True)
                self.console_switch_started = False
            # As on attach, QMP commands for distinct NVMe devices must not
            # overlap. The host-side profile unbind is independent and uses
            # QGA, so it can complete alongside the serial library detaches.
            with ThreadPoolExecutor(max_workers=2) as parallel:
                profile_release = (
                    parallel.submit(self.volume.bind_user_profile, self.username,
                                    bind=False, admin=True)
                    if self.profile_bound else None)
                for item in self.libraries:
                    item.detach()
                if profile_release is not None:
                    profile_release.result()
                    self.profile_bound = False
            self.libraries_attached = False
            self.scope.close()
            host.active_session = None
            LOG.info(
                "Developer cleanup %s completed in %.2fs",
                self.session, monotonic() - started)
            return True
        if self.pattern_sender is not None:
            if not self.pattern_sender.stop():
                return False
            self.pattern_sender = None
        if self.guest_started and host.guest.cleanup(
                self.session, self.account, self.username, self.setup, self.app_id) is not True:
            return False
        guest_closed = monotonic()
        # QMP library detach and QGA console release are independent. The
        # executor is joined even on failure, so neither path leaks a thread.
        with ThreadPoolExecutor(max_workers=2) as parallel:
            detach = (parallel.submit(self.library.detach)
                      if self.library_attached else None)

            def switch_and_release():
                if self.console_switch_started:
                    if self.steam_selected and not getattr(host, "native_steam", False):
                        self.volume.set_portable_steam(enabled=False, username=self.username)
                    self.volume.switch_console(
                        self.username, host.idle_username, portable_target=False,
                        reboot=getattr(host, "portable_login_reboot", False))

            switch = (parallel.submit(switch_and_release)
                      if self.console_switch_started else None)
            if detach is not None:
                detach.result()
                self.library_attached = False
            if switch is not None:
                switch.result()
                self.steam_selected = False
                self.console_switch_started = False
                if (getattr(host, "portable_login_reboot", False)
                        and self.sender is not None):
                    self.sender.synchronize_clock()
                    if not self.sender.configure():
                        raise RuntimeError(
                            "The Windows idle session did not restore its egress")
        library_detached = monotonic()
        console_switched = monotonic()
        if self.profile_bound:
            self.volume.bind_user_profile(self.username, bind=False)
            self.profile_bound = False
        profile_detached = monotonic()
        self.scope.close()
        host.active_session = None
        LOG.info(
            "Warm cleanup %s timings: guest=%.2fs library=%.2fs console=%.2fs "
            "profile=%.2fs network=%.2fs total=%.2fs",
            self.session, guest_closed - started, library_detached - guest_closed,
            console_switched - library_detached, profile_detached - console_switched,
            monotonic() - profile_detached, monotonic() - started,
        )
        return True
