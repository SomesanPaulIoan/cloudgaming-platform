"""Attach and safely eject a supplemental profile disk on a running Windows VM."""
import fcntl
import json
import logging
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import shutil
import stat
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic, sleep
from uuid import UUID, uuid4

from staging_qemu import QemuLauncher
from windows_save_qga import POWERSHELL, WindowsSaveQga, powershell, ready_agent

PROFILE_VOLUME_BYTES = 16 * 1024**3
PROFILE_MIN_FREE_BYTES = 20 * 1024**3
LOG = logging.getLogger(__name__)


class WindowsProfileVolume:
    def __init__(self, qmp_path, agent_path, disk, volume_id, *, bus, verify_owner, qmp=QemuLauncher.qmp,
                 pending_init=None):
        self.nvme = isinstance(bus, str) and bus.startswith("warm-")
        if (not isinstance(volume_id, UUID)
                or not re.fullmatch(r"[a-z0-9-]+\.0" if not self.nvme
                                    else r"[a-z0-9-]+", bus)):
            raise ValueError("Invalid Windows profile volume identity")
        disk = Path(disk)
        metadata = disk.lstat()
        if (disk.suffix != ".qcow2" or not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1
                or metadata.st_mode & 0o077):
            raise ValueError("Expected a private, standalone profile volume")
        self.disk = disk.resolve(strict=True)
        self.pending_init = pending_init
        image = json.loads(subprocess.check_output(
            ["qemu-img", "info", "--output=json", str(self.disk)], timeout=15))
        details = image.get("format-specific", {}).get("data", {})
        if (image.get("format") != "qcow2" or image.get("backing-filename")
                or details.get("data-file") or details.get("corrupt")):
            raise ValueError("Profile disk must be an independent QCOW2 image")
        self.serial = ("pcgp" + volume_id.hex[:16]) if self.nvme else ("pcg-" + volume_id.hex)
        # A fixed node name makes a second attachment fail even if another
        # lease races to attach a different volume to the same VM.
        self.node = "pcg-profile"
        self.device = "pcg-profile-ctrl" if self.nvme else "pcg-profile-usb"
        self.qmp_path = qmp_path
        self.agent_path = agent_path
        self.bus = bus
        self.verify_owner = verify_owner
        self.qmp = qmp

    def seat_password(self):
        """Keep one technical Windows password for a portable account."""
        path = self.disk.parent / "seat-password"
        if path.exists():
            metadata = path.lstat()
            if (not stat.S_ISREG(metadata.st_mode) or path.is_symlink()
                    or metadata.st_uid != os.geteuid() or stat.S_IMODE(metadata.st_mode) != 0o600):
                raise RuntimeError("Unexpected portable seat password file")
            value = path.read_bytes()
        else:
            value = (secrets.token_urlsafe(32) + "Aa9!").encode("ascii")
            with NamedTemporaryFile(dir=path.parent, mode="wb", delete=False) as pending:
                pending.write(value)
                pending.flush()
                os.fchmod(pending.fileno(), 0o600)
                os.fsync(pending.fileno())
            try:
                os.replace(pending.name, path)
            except BaseException:
                Path(pending.name).unlink(missing_ok=True)
                raise
        if not 12 <= len(value) <= 256 or b"\0" in value or b"\r" in value or b"\n" in value:
            raise RuntimeError("Invalid portable seat password")
        return value.decode("ascii")

    def attach(self):
        self.verify_owner()
        # Recover from an interrupted cleanup that left the fixed profile
        # device/node attached. The warm handoff lock guarantees this slot has
        # no concurrent lease, so a remaining node is always stale.
        try:
            self.qmp(self.qmp_path, "device_del", {"id": self.device})
        except RuntimeError as error:
            if "not found" not in str(error).lower():
                raise
        try:
            self.qmp(self.qmp_path, "blockdev-del", {"node-name": self.node})
        except RuntimeError as error:
            message = str(error).lower()
            if "not found" not in message and "failed to find node" not in message:
                raise
        self.qmp(self.qmp_path, "blockdev-add", {
            "driver": "qcow2", "node-name": self.node, "backing": None,
            "file": {"driver": "file", "filename": str(self.disk)},
        })
        try:
            if self.nvme:
                self.qmp(self.qmp_path, "device_add", {
                    "driver": "nvme", "id": self.device, "bus": self.bus,
                    "serial": self.serial, "drive": self.node,
                })
            else:
                self.qmp(self.qmp_path, "device_add", {
                    "driver": "usb-storage", "id": self.device, "drive": self.node,
                    "bus": self.bus, "serial": self.serial, "removable": False,
                })
        except RuntimeError:
            # If QEMU committed the device before disconnecting, blockdev-del
            # will refuse to remove an in-use node.
            try:
                self.qmp(self.qmp_path, "blockdev-del", {"node-name": self.node})
            except RuntimeError as cleanup:
                raise RuntimeError("Profile attachment requires reconciliation") from cleanup
            raise

    def activate(self, username, *, admin=False):
        """Mount a prepared NTFS volume and grant its current limited seat access."""
        if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", username):
            raise ValueError("Expected a limited Windows profile account")
        if admin and username != "pcg-dev":
            raise ValueError("Only the dedicated developer account may use an admin profile")
        expected_admin = "$true" if admin else "$false"
        self.verify_owner()
        with ready_agent(self.agent_path, timeout=60) as send:
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", rf"""
$ErrorActionPreference='Stop'
$user = Get-LocalUser -Name '{username}'
$administrators = Get-LocalGroupMember -SID 'S-1-5-32-544'
$isAdministrator = $user.SID -in @($administrators.SID)
if (!$user.Enabled -or ($isAdministrator -ne {expected_admin})) {{
    throw 'Expected an enabled limited profile account'
}}
for ($i = 0; $i -lt 12; ++$i) {{
    $disks = @(Get-Disk | Where-Object {{
        $_.SerialNumber -and (
            $_.SerialNumber.Trim() -ceq '{self.serial}' -or
            ($_.BusType -eq 'NVMe' -and $_.SerialNumber.Trim().StartsWith('{self.serial}')))
    }})
    if ($disks.Count) {{ break }}
    Start-Sleep -Seconds 1
}}
$usb = $disks.Count -eq 1 -and $disks[0].BusType -eq 'USB' -and
    $disks[0].Model.Trim() -eq 'QEMU HARDDISK'
$nvme = $disks.Count -eq 1 -and $disks[0].BusType -eq 'NVMe' -and
    $disks[0].Model -eq 'QEMU NVMe Ctrl'
if (!($usb -or $nvme) -or $disks[0].IsBoot -or
        $disks[0].IsSystem -or $disks[0].IsReadOnly) {{
    throw 'Expected one writable profile disk'
}}
$disk = $disks[0]
if ($disk.IsOffline) {{ Set-Disk -Number $disk.Number -IsOffline $false }}
if ($disk.PartitionStyle -eq 'RAW') {{
    if ({'$false' if self.pending_init is not None else '$true'}) {{ throw 'Existing profile volume has no partition table' }}
    Initialize-Disk -Number $disk.Number -PartitionStyle GPT
    $fresh = New-Partition -DiskNumber $disk.Number -UseMaximumSize -AssignDriveLetter
    $fresh | Format-Volume -FileSystem NTFS -NewFileSystemLabel 'PCG-PROFILE' -Confirm:$false | Out-Null
}}
$parts = @(Get-Partition -DiskNumber $disk.Number | Where-Object {{
    $volume = $_ | Get-Volume -ErrorAction SilentlyContinue
    $volume.FileSystem -eq 'NTFS' -and $volume.FileSystemLabel -ceq 'PCG-PROFILE'
}})
if ($parts.Count -ne 1) {{ throw 'Expected one prepared NTFS profile partition' }}
$partition = $parts[0]
if ($partition.DriveLetter -ne 'P') {{
    $occupied = Get-Volume -DriveLetter P -ErrorAction SilentlyContinue
    if ($occupied) {{
        # A previous abnormal session end may leave its profile volume mounted
        # at P:. Offline the stale profile disk instead of crashing the new
        # session. Only QEMU profile disks (serial pcg-*/pcgp*) are released;
        # anything else is treated as a real conflict.
        $stalePart = $occupied | Get-Partition -ErrorAction SilentlyContinue |
            Select-Object -First 1
        $staleDisk = if ($stalePart) {{
            Get-Disk -Number $stalePart.DiskNumber -ErrorAction SilentlyContinue
        }} else {{ $null }}
        if (!$staleDisk -or $staleDisk.IsBoot -or $staleDisk.IsSystem -or
                !$staleDisk.SerialNumber) {{
            throw 'Profile drive letter is occupied by an unrecognized disk'
        }}
        $staleSerial = $staleDisk.SerialNumber.Trim()
        if (!($staleSerial -like 'pcg-*' -or $staleSerial -like 'pcgp*')) {{
            throw 'Profile drive letter is occupied by a non-profile disk'
        }}
        Set-Disk -Number $staleDisk.Number -IsOffline $true
        Start-Sleep -Milliseconds 400
        if (Get-Volume -DriveLetter P -ErrorAction SilentlyContinue) {{
            throw 'Profile drive letter could not be released'
        }}
    }}
    Set-Partition -InputObject $partition -NewDriveLetter P
}}
$mounted = Get-Partition -DriveLetter P
if ($mounted.DiskNumber -ne $disk.Number) {{ throw 'Profile drive letter has the wrong owner' }}
$path = 'P:\Profile'
if ((Test-Path -LiteralPath $path) -and
    ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {{
    throw 'Profile path is a reparse point'
}}
$null = [IO.Directory]::CreateDirectory($path)
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetAccessRuleProtection($true, $false)
$system = [Security.Principal.SecurityIdentifier]::new('S-1-5-18')
$acl.SetOwner($system)
foreach ($sid in @($system, [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544'), $user.SID)) {{
    $rights = if ($sid -eq $user.SID) {{ 'Modify' }} else {{ 'FullControl' }}
    $rule = [Security.AccessControl.FileSystemAccessRule]::new(
        $sid, $rights, 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}}
Set-Acl -LiteralPath $path -AclObject $acl
'PROFILE_ACTIVE'
"""], timeout=45)
        if result != "PROFILE_ACTIVE":
            raise RuntimeError("Windows did not confirm the mounted profile volume")
        if self.pending_init is not None:
            self.pending_init.unlink(missing_ok=True)
            self.pending_init = None

    def bind_user_profile(self, username, *, bind, admin=False):
        """Switch the local user's profile path while the Windows hive is unloaded."""
        if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", username) or type(bind) is not bool:
            raise ValueError("Invalid portable Windows profile operation")
        if admin and username != "pcg-dev":
            raise ValueError("Only the dedicated developer account may use an admin profile")
        self.verify_owner()
        action = "Bind" if bind else "Unbind"
        source = Path(__file__).with_name("guest") / "windows" / "Set-PortableSeatProfile.ps1"
        target = PureWindowsPath(r"C:\Program Files\CloudGaming\Customer") / source.name
        with ready_agent(self.agent_path, timeout=30) as send:
            WindowsSaveQga._write(send, target, source.read_bytes())
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                "-File", str(target), "-Action", action, "-SeatUser", username,
                *(["-AllowDeveloperAdministrator"] if admin else [])],
                timeout=300 if bind else 30)
        if result != ("PORTABLE_PROFILE_BOUND" if bind else "PORTABLE_PROFILE_UNBOUND"):
            raise RuntimeError("Windows did not confirm the requested profile binding")

    def repair_portable_profile(self, username):
        """Re-seed an unusable portable profile from the initialized native one."""
        if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", username):
            raise ValueError("Invalid portable Windows profile user")
        self.verify_owner()
        assets = Path(__file__).with_name("guest") / "windows"
        root = PureWindowsPath(r"C:\Program Files\CloudGaming\Customer")
        script = root / "Repair-PortableSeatProfile.ps1"
        with ready_agent(self.agent_path, timeout=60) as send:
            for name in ("CustomerConsole.cs", script.name):
                WindowsSaveQga._write(send, root / name, (assets / name).read_bytes())
            result = powershell(send, [
                "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                "-File", str(script), "-SeatUser", username,
            ], timeout=600)
        if result != "PORTABLE_PROFILE_RESEEDED":
            raise RuntimeError("Windows did not reseed the portable profile")

    def verify_user_profile(self, username, *, portable=True):
        if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", username):
            raise ValueError("Invalid portable Windows profile user")
        profile_path = r"P:\Profile\Windows" if portable else (
            str(PureWindowsPath(r"C:\Users") / username))
        self.verify_owner()
        with ready_agent(self.agent_path, timeout=30) as send:
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", rf"""
$ErrorActionPreference='Stop'
$user = Get-LocalUser -Name '{username}'
$sid = $user.SID.Value
$profile = Get-CimInstance Win32_UserProfile -Filter "SID='$sid'"
if (!$profile.Loaded -or $profile.LocalPath -ne '{profile_path}' -or
        ($profile.Status -band 1) -or !(Test-Path "Registry::HKEY_USERS\$sid")) {{
    throw 'Windows did not load the expected non-temporary user profile'
}}
'PORTABLE_PROFILE_LOADED'
"""], timeout=25)
        if result != "PORTABLE_PROFILE_LOADED":
            raise RuntimeError("The Windows profile is not active on the attached volume")

    def switch_console(self, source_user, target_user, *, portable_target, reboot=False,
                       developer_source=False, developer_target=False):
        """Switch between two pre-enrolled local accounts without exporting their passwords."""
        if (source_user == target_user or type(portable_target) is not bool
                or type(reboot) is not bool
                or any(not re.fullmatch(r"pcg-[a-z0-9]{1,16}", name)
                       for name in (source_user, target_user))):
            raise ValueError("Invalid Windows console switch")
        if (developer_source and source_user != "pcg-dev") or (
                developer_target and target_user != "pcg-dev") or (
                developer_source and developer_target):
            raise ValueError("Invalid developer Windows console switch")
        if reboot:
            return self._switch_console_reboot(
                source_user, target_user, portable_target=portable_target)
        self.verify_owner()
        assets = Path(__file__).with_name("guest") / "windows"
        root = PureWindowsPath(r"C:\Program Files\CloudGaming\Customer")
        enroll = root / "Enable-QAPilotAutologon.ps1"
        switch = root / "Switch-PortableSeatConsole.ps1"
        with ready_agent(self.agent_path, timeout=30) as send:
            for name in ("CustomerConsole.cs", enroll.name, switch.name):
                WindowsSaveQga._write(send, root / name, (assets / name).read_bytes())
            try:
                result = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                    "RemoteSigned", "-Command", rf"""
$ErrorActionPreference='Stop'
Add-Type -Path '{root / 'CustomerConsole.cs'}'
$source = Get-LocalUser -Name '{source_user}'
$target = Get-LocalUser -Name '{target_user}'
$targetActive = if ({'$true' if developer_target else '$false'}) {{
    [CustomerConsole]::IsDeveloperOwnedBy($target.SID.Value)
}} else {{
    [CustomerConsole]::IsOwnedBy($target.SID.Value)
}}
$sourceActive = if ({'$true' if developer_source else '$false'}) {{
    [CustomerConsole]::IsDeveloperOwnedBy($source.SID.Value)
}} else {{
    [CustomerConsole]::IsOwnedBy($source.SID.Value)
}}
if ($targetActive -and
        !(Test-Path "Registry::HKEY_USERS\$($source.SID.Value)")) {{
    'PORTABLE_CONSOLE_SWITCHED'
    return
}}
if (!$sourceActive) {{ throw 'Unexpected console owner' }}
$winlogon = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$existing = Get-ItemProperty -LiteralPath $winlogon
if ($existing.DefaultPassword -or
        ($existing.AutoAdminLogon -eq '1' -and $existing.DefaultUserName -ne $source.Name)) {{
    throw 'Unexpected existing automatic logon configuration'
}}
try {{
    Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '0'
    & '{enroll}' -SeatUser '{target_user}' -UseStoredSeatPassword {'-AllowDeveloperAdministrator' if developer_target else ''} | Out-Null
    & '{switch}' -SourceUser '{source_user}' -TargetUser '{target_user}' {'-PortableTarget' if portable_target else ''} {'-DeveloperTarget' if developer_target else ''} {'-DeveloperSource' if developer_source else ''}
}} catch {{
    'PORTABLE_CONSOLE_ERROR: ' + $_.Exception.Message
}} finally {{
    Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '0'
    Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '0'
}}
"""], timeout=380)
            except TimeoutError:
                LOG.warning("Windows console switch timed out; using the verified reboot logon path")
                return self._switch_console_reboot(
                    source_user, target_user, portable_target=portable_target)
            except RuntimeError as error:
                if "Unexpected console owner" not in str(error):
                    raise
                LOG.warning("Windows console owner was lost; using the verified reboot logon path")
                return self._switch_console_reboot(
                    source_user, target_user, portable_target=portable_target)
        if (result.startswith("PORTABLE_CONSOLE_ERROR: ")
                and "session-4-token-error-1008" in result
                and not reboot):
            LOG.warning("Windows console switch returned token error 1008; "
                        "using the verified reboot logon path")
            return self._switch_console_reboot(
                source_user, target_user, portable_target=portable_target)
        if result.startswith("PORTABLE_CONSOLE_ERROR: "):
            raise RuntimeError(result)
        if result != "PORTABLE_CONSOLE_SWITCHED":
            raise RuntimeError("The target Windows user did not take ownership of the console")

    def _switch_console_reboot(self, source_user, target_user, *, portable_target):
        """Load the selected profile at boot instead of during an active session."""
        self.verify_owner()
        assets = Path(__file__).with_name("guest") / "windows"
        root = PureWindowsPath(r"C:\Program Files\CloudGaming\Customer")
        secret = PureWindowsPath(r"C:\ProgramData\CloudGamingV2\seat-password.tmp")
        password = self.seat_password().encode("ascii") if target_user == "pcg-client" else None
        profile_path = (
            r"P:\Profile\Windows"
            if portable_target
            else rf"C:\Users\{target_user}"
        )
        with ready_agent(self.agent_path, timeout=60) as send:
            powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
                rf"""
$path = '{PureWindowsPath(r'C:\ProgramData\CloudGamingV2')}'
$null = [IO.Directory]::CreateDirectory($path)
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetAccessRuleProtection($true, $false)
$acl.SetOwner([Security.Principal.SecurityIdentifier]::new('S-1-5-18'))
foreach ($sid in @('S-1-5-18', 'S-1-5-32-544')) {{
    $rule = [Security.AccessControl.FileSystemAccessRule]::new(
        [Security.Principal.SecurityIdentifier]::new($sid),
        'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}}
Set-Acl -LiteralPath $path -AclObject $acl
"""])
            for name in ("CustomerConsole.cs", "Enable-QAPilotAutologon.ps1",
                         "Switch-PortableSeatConsoleReboot.ps1"):
                WindowsSaveQga._write(send, root / name, (assets / name).read_bytes())
            if password is not None:
                WindowsSaveQga._write(send, secret, password)
            result = powershell(send, [
                "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                "-File", str(root / "Switch-PortableSeatConsoleReboot.ps1"),
                "-SourceUser", source_user, "-TargetUser", target_user,
                *(["-PortableTarget"] if portable_target else []),
                *(["-PortablePasswordFile", str(secret)] if password is not None else []),
            ], timeout=90)
            if result != "REBOOT_LOGON_ARMED":
                raise RuntimeError("Windows did not arm the requested boot logon")
            try:
                send("guest-exec", {
                    "path": r"C:\Windows\System32\shutdown.exe",
                    "arg": ["/r", "/f", "/t", "0"],
                    "capture-output": False,
                })
            except (OSError, RuntimeError):
                pass
        sleep(15)
        with ready_agent(self.agent_path, timeout=300) as send:
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                "RemoteSigned", "-Command", rf"""
$ErrorActionPreference='Stop'
Add-Type -Path '{root / 'CustomerConsole.cs'}'
$source = Get-LocalUser -Name '{source_user}'
$target = Get-LocalUser -Name '{target_user}'
$profilePath = '{profile_path}'
for ($attempt = 0; $attempt -lt 180; ++$attempt) {{
    $profile = Get-CimInstance Win32_UserProfile -Filter "SID='$($target.SID.Value)'" `
        -ErrorAction SilentlyContinue
    if ([CustomerConsole]::IsOwnedBy($target.SID.Value) -and
            !(Test-Path "Registry::HKEY_USERS\$($source.SID.Value)") -and
            (Test-Path "Registry::HKEY_USERS\$($target.SID.Value)") -and
            $profile.Loaded -and $profile.LocalPath -eq $profilePath -and
            !($profile.Status -band 1)) {{
        'BOOT_CONSOLE_SWITCHED'
        return
    }}
    Start-Sleep -Seconds 1
}}
$diagnostics = 'P:\Profile\CloudGamingDiagnostics'
if (Test-Path -LiteralPath 'P:\Profile') {{
    $null = [IO.Directory]::CreateDirectory($diagnostics)
    $console = [CustomerConsole]::DescribeConsole($target.SID.Value)
    $profile = Get-CimInstance Win32_UserProfile -Filter "SID='$($target.SID.Value)'" `
        -ErrorAction SilentlyContinue
    $startup = @(Get-Process -Name winlogon,logonui,userinit,explorer `
        -ErrorAction SilentlyContinue | ForEach-Object {{
            "$($_.ProcessName):$($_.SessionId)"
        }}) -join ','
    $profileEvents = @(Get-WinEvent -FilterHashtable @{{
        LogName='Microsoft-Windows-User Profile Service/Operational'
        StartTime=(Get-Date).AddMinutes(-8)
    }} -ErrorAction SilentlyContinue | Select-Object -First 80 |
        ForEach-Object {{
            [pscustomobject]@{{
                time=$_.TimeCreated.ToUniversalTime().ToString('o')
                id=$_.Id
                level=$_.LevelDisplayName
                message=$_.Message
            }}
        }})
    $winlogonEvents = @(Get-WinEvent -FilterHashtable @{{
        LogName='Microsoft-Windows-Winlogon/Operational'
        StartTime=(Get-Date).AddMinutes(-8)
    }} -ErrorAction SilentlyContinue | Select-Object -First 80 |
        ForEach-Object {{
            [pscustomobject]@{{
                time=$_.TimeCreated.ToUniversalTime().ToString('o')
                id=$_.Id
                level=$_.LevelDisplayName
                message=$_.Message
            }}
        }})
    $groupPolicyEvents = @(Get-WinEvent -FilterHashtable @{{
        LogName='Microsoft-Windows-GroupPolicy/Operational'
        StartTime=(Get-Date).AddMinutes(-8)
    }} -ErrorAction SilentlyContinue | Select-Object -First 80 |
        ForEach-Object {{
            [pscustomobject]@{{
                time=$_.TimeCreated.ToUniversalTime().ToString('o')
                id=$_.Id
                level=$_.LevelDisplayName
                message=$_.Message
            }}
        }})
    $applicationErrors = @(Get-WinEvent -FilterHashtable @{{
        LogName='Application'; StartTime=(Get-Date).AddMinutes(-8); Level=1,2,3
    }} -ErrorAction SilentlyContinue | Select-Object -First 50 |
        ForEach-Object {{
            [pscustomobject]@{{
                time=$_.TimeCreated.ToUniversalTime().ToString('o')
                id=$_.Id
                provider=$_.ProviderName
                message=$_.Message
            }}
        }})
    $securityEvents = @()
    try {{
        $securityEvents = @(Get-WinEvent -FilterHashtable @{{
            LogName='Security'; StartTime=(Get-Date).AddMinutes(-8)
            Id=4624,4625,4634,4647,7001,7002
        }} -ErrorAction Stop | Select-Object -First 80 |
            ForEach-Object {{
                [pscustomobject]@{{
                    time=$_.TimeCreated.ToUniversalTime().ToString('o')
                    id=$_.Id
                    message=$_.Message
                }}
            }})
    }} catch {{
        $securityEvents = @([pscustomobject]@{{error=$_.Exception.Message}})
    }}
    $profileList = Get-ItemProperty `
        -LiteralPath "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$($target.SID.Value)" `
        -ErrorAction SilentlyContinue | Select-Object * -ExcludeProperty PS*
    $winlogonSettings = Get-ItemProperty `
        -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon' |
        Select-Object AutoAdminLogon,DefaultUserName,DefaultDomainName,
            ForceAutoLogon,Shell,Userinit
    $diagnostic = [ordered]@{{
        console = $console
        startup = $startup
        target_loaded = [bool]$profile.Loaded
        target_path = [string]$profile.LocalPath
        target_status = [int]$profile.Status
        profile_list = $profileList
        profile_events = $profileEvents
        winlogon_events = $winlogonEvents
        group_policy_events = $groupPolicyEvents
        application_errors = $applicationErrors
        security_events = $securityEvents
        winlogon = $winlogonSettings
    }}
    [IO.File]::WriteAllText(
        (Join-Path $diagnostics 'console-reboot-error.json'),
        ($diagnostic | ConvertTo-Json -Depth 6),
        [Text.UTF8Encoding]::new($false))
}}
'BOOT_CONSOLE_ERROR'
"""], timeout=230)
        if result != "BOOT_CONSOLE_SWITCHED":
            raise RuntimeError("The target Windows user did not own the console after reboot")

    def set_portable_steam(self, *, enabled, username):
        """Select the per-volume Steam installation from a trusted controller."""
        if (type(enabled) is not bool
                or not isinstance(username, str)
                or not re.fullmatch(r"pcg-[a-z0-9]{1,16}", username)):
            raise ValueError("Invalid portable Steam mode")
        self.verify_owner()
        assets = Path(__file__).with_name("guest") / "windows"
        root = PureWindowsPath(r"C:\Program Files\CloudGaming\Customer")
        resolver = root / "Get-CustomerSteamRoot.ps1"
        expected = "PORTABLE_STEAM_ENABLED" if enabled else "PORTABLE_STEAM_DISABLED"
        last_error = None
        for attempt in range(3):
            try:
                with ready_agent(self.agent_path, timeout=45) as send:
                    WindowsSaveQga._write(send, resolver, (assets / resolver.name).read_bytes())
                    result = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", rf"""
$ErrorActionPreference='Stop'
if (Get-Process steam,steamwebhelper -ErrorAction SilentlyContinue) {{
    throw 'Steam must be stopped before changing the profile volume'
}}
$flag = '{root / 'portable-steam'}'
if ({'$true' if enabled else '$false'}) {{
    $parent = Get-Item -LiteralPath 'P:\Profile' -Force
    if (!$parent.PSIsContainer -or ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            !(Get-Acl -LiteralPath $parent.FullName).AreAccessRulesProtected) {{
        throw 'Expected the active protected profile root'
    }}
    $steam = 'P:\Profile\Steam'
    if (Test-Path -LiteralPath $steam) {{
        $existing = Get-Item -LiteralPath $steam -Force
        if (!$existing.PSIsContainer -or ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {{
            throw 'Unexpected per-account Steam path'
        }}
    }} else {{
        $null = [IO.Directory]::CreateDirectory($steam)
    }}
    $binary = Join-Path $steam 'steam.exe'
    if (!(Test-Path -LiteralPath $binary)) {{
        $source = Join-Path ${{env:ProgramFiles(x86)}} 'Steam\steam.exe'
        $seedSignature = Get-AuthenticodeSignature -LiteralPath $source
        if ($seedSignature.Status -ne 'Valid' -or $seedSignature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {{
            throw 'The stock Steam bootstrap did not pass Valve signature verification'
        }}
        [IO.File]::Copy($source, $binary, $false)
    }}
    # The portable root must also host the Steam service helper, otherwise the
    # client logs "Failed to create Service pipe / Failed to connect to Steam
    # Service" and the Rockstar entitlement check cannot reach Steam.
    foreach ($serviceFile in @('steamservice.exe', 'SteamService.dll',
            'steamxboxutil64.exe', 'secure_desktop_capture.exe',
            'steamerrorreporter.exe')) {{
        $serviceSource = Join-Path ${{env:ProgramFiles(x86)}} ('Common Files\Steam\' + $serviceFile)
        if (!(Test-Path -LiteralPath $serviceSource -PathType Leaf)) {{ continue }}
        $serviceTarget = Join-Path $steam $serviceFile
        $serviceSignature = Get-AuthenticodeSignature -LiteralPath $serviceSource
        if ($serviceSignature.Status -ne 'Valid' -or
                $serviceSignature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {{
            throw 'The stock Steam service helper did not pass Valve signature verification'
        }}
        if (!(Test-Path -LiteralPath $serviceTarget -PathType Leaf)) {{
            [IO.File]::Copy($serviceSource, $serviceTarget, $false)
        }}
    }}
    $aclMarker = 'P:\Profile\.steam-acl-ready'
    if (!(Test-Path -LiteralPath $aclMarker -PathType Leaf)) {{
        $seat = Get-LocalUser -Name '{username}'
        & icacls.exe $steam /grant ('*' + $seat.SID.Value + ':(OI)(CI)F') /T /C /Q | Out-Null
        if ($LASTEXITCODE -ne 0) {{ throw 'Could not grant the seat access to its Steam installation' }}
        [IO.File]::WriteAllText($aclMarker, 'ready')
    }}
    $file = Get-Item -LiteralPath $binary -Force
    $signature = Get-AuthenticodeSignature -LiteralPath $binary
    if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            $signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {{
        throw 'The per-account Steam binary did not pass Valve signature verification'
    }}
    [IO.File]::WriteAllText($flag, 'portable')
    'PORTABLE_STEAM_ENABLED'
}} else {{
    [IO.File]::Delete($flag)
    'PORTABLE_STEAM_DISABLED'
}}
"""], timeout=60)
                if result == expected:
                    return
                last_error = RuntimeError(
                    f"unexpected portable Steam receipt: {result[-300:] or '<empty>'}")
            except (ConnectionError, OSError, TimeoutError, RuntimeError) as error:
                last_error = error
            if attempt < 2:
                LOG.warning("Portable Steam mode %s was not confirmed; retrying",
                            "enable" if enabled else "disable")
                sleep(1)
        raise RuntimeError("The per-account Steam installation could not be selected") from last_error

    def logoff_user(self, username):
        """Close the verified console after streaming is revoked and saves are committed."""
        if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", username):
            raise ValueError("Invalid portable Windows profile user")
        self.verify_owner()
        assets = Path(__file__).with_name("guest") / "windows"
        root = PureWindowsPath(r"C:\Program Files\CloudGaming\Customer")
        script = root / "Close-PortableSeatSession.ps1"
        with ready_agent(self.agent_path, timeout=30) as send:
            for name in ("CustomerConsole.cs", script.name):
                WindowsSaveQga._write(send, root / name, (assets / name).read_bytes())
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                "-File", str(script), "-SeatUser", username], timeout=60)
        if result != "PORTABLE_PROFILE_LOGGED_OFF":
            raise RuntimeError("The Windows user did not release its profile")

    def detach(self):
        """Take the disk offline after the caller has saved and logged off the user."""
        self.verify_owner()
        with ready_agent(self.agent_path, timeout=60) as send:
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", rf"""
$ErrorActionPreference='Stop'
$disks = @(Get-Disk | Where-Object {{
    $_.SerialNumber -and (
        $_.SerialNumber.Trim() -ceq '{self.serial}' -or
        ($_.BusType -eq 'NVMe' -and $_.SerialNumber.Trim().StartsWith('{self.serial}')))
}})
if ($disks.Count -eq 0) {{
    # Already detached during an interrupted cleanup; idempotent success.
    'PROFILE_ALREADY_OFFLINE'
    return
}}
if ($disks.Count -ne 1) {{ throw 'Profile disk identity is ambiguous' }}
$usb = $disks[0].BusType -eq 'USB' -and $disks[0].Model.Trim() -eq 'QEMU HARDDISK'
$nvme = $disks[0].BusType -eq 'NVMe' -and $disks[0].Model -eq 'QEMU NVMe Ctrl'
if (!($usb -or $nvme) -or
        $disks[0].IsBoot -or $disks[0].IsSystem) {{ throw 'Profile disk identity is ambiguous' }}
$disk = $disks[0]
if (!$disk.IsOffline) {{
    Set-Disk -Number $disk.Number -IsOffline $true
}}
if (!(Get-Disk -Number $disk.Number).IsOffline) {{ throw 'Profile disk is still online' }}
'PROFILE_OFFLINE'
"""], timeout=25)
        if result not in ("PROFILE_OFFLINE", "PROFILE_ALREADY_OFFLINE"):
            raise RuntimeError("Windows did not confirm profile disk offline")
        self.verify_owner()
        try:
            self.qmp(self.qmp_path, "device_del", {"id": self.device})
        except RuntimeError as error:
            if "not found" not in str(error).lower():
                raise
        deadline = monotonic() + 15
        while monotonic() < deadline:
            try:
                self.qmp(self.qmp_path, "blockdev-del", {"node-name": self.node})
                return
            except RuntimeError as error:
                message = str(error).lower()
                if "not found" in message or "failed to find node" in message:
                    return
                if "in use" not in message:
                    raise
                sleep(0.25)
        raise TimeoutError("QEMU still retains the profile disk after eject")

class WindowsPortableProfiles:
    """Store supplemental disks separately from the legacy system overlays."""
    def __init__(self, profile_mount, qemu_uid, qemu_gid):
        mount = Path(profile_mount)
        source = subprocess.check_output(
            ["findmnt", "-n", "--mountpoint", str(mount), "-o", "SOURCE"],
            timeout=5, text=True).strip()
        if source != "/dev/mapper/pcg-windows-profile" or mount.is_symlink():
            raise ValueError("Expected the dedicated encrypted Windows profile mount")
        if type(qemu_uid) is not int or qemu_uid < 1 or type(qemu_gid) is not int or qemu_gid < 1:
            raise ValueError("Expected an unprivileged QEMU identity")
        self.root = mount.resolve(strict=True) / "portable"
        self.qemu_uid, self.qemu_gid = qemu_uid, qemu_gid
        self.root.mkdir(mode=0o750, exist_ok=True)
        self._directory(self.root)

    def _directory(self, path):
        owner = path.lstat()
        if not stat.S_ISDIR(owner.st_mode) or owner.st_uid != 0 or owner.st_mode & 0o027:
            raise RuntimeError("Unexpected portable profile directory permissions")
        os.chown(path, 0, self.qemu_gid)
        # mkdir's mode is filtered by the worker's umask. QEMU needs to
        # traverse the directories, while the profile image stays private.
        path.chmod(0o710)

    def volume(self, account, qmp_path, agent_path, *, bus, verify_owner):
        if type(account) is not int or account < 1:
            raise ValueError("Expected an authorized catalog account ID")
        directory = self.root / str(account)
        with (self.root / ".profiles.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not directory.exists():
                if shutil.disk_usage(self.root).free < PROFILE_MIN_FREE_BYTES:
                    raise RuntimeError("Insufficient space for a new Windows profile volume")
                with TemporaryDirectory(prefix=".creating-", dir=self.root) as temporary:
                    seed = Path(temporary) / "profile"
                    seed.mkdir(mode=0o750)
                    self._directory(seed)
                    image = seed / "profile.qcow2"
                    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2",
                                    str(image), str(PROFILE_VOLUME_BYTES)],
                                   check=True, timeout=20)
                    os.chown(image, self.qemu_uid, self.qemu_gid)
                    image.chmod(0o600)
                    marker = seed / "volume-id"
                    marker.write_text(str(uuid4()) + "\n")
                    marker.chmod(0o600)
                    (seed / "initialization-pending").touch(mode=0o600)
                    seed.rename(directory)
            self._directory(directory)
            volume_id = UUID((directory / "volume-id").read_text().strip())
            image = directory / "profile.qcow2"
            if image.lstat().st_uid != self.qemu_uid:
                raise RuntimeError("The profile is owned by a different QEMU account")
            pending = directory / "initialization-pending"
            if pending.exists() and (not stat.S_ISREG(pending.lstat().st_mode) or pending.stat().st_uid != 0):
                raise RuntimeError("Unexpected portable profile initialization marker")
            return WindowsProfileVolume(qmp_path, agent_path, image, volume_id, bus=bus,
                verify_owner=verify_owner, pending_init=pending if pending.exists() else None)
