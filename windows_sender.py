"""Run the pinned GOLDEN sender in the customer's limited interactive seat."""
from base64 import b64encode
from contextlib import suppress
from hashlib import sha256
from ipaddress import IPv4Network
import logging
import os
import re
from pathlib import Path
from time import monotonic, sleep, time_ns

from windows_interactive import SCRIPTS, launch_receipt, read_launch_receipt
from windows_lease_network import GUEST_ADDRESS, MEDIA_MAC, WindowsLeaseNetwork
from windows_media_exchange import WindowsMediaExchange
from windows_pilot_signaling import SignalingConflict
from windows_save_qga import POWERSHELL, WindowsSaveQga, powershell, ready_agent
from windows_games import CATALOG_APP_IDS, STANDARD_CATALOG_APP_IDS, game

LOG = logging.getLogger(__name__)

CS2_VIDEO_KBPS = frozenset((5000, 8000, 12000, 15000, 20000, 25000))
CS2_AUDIO_KBPS = frozenset((64, 96, 128, 160, 192))
CS2_AUDIO_FRAME_MS = frozenset((10, 20))
CS2_PLAYOUT_MAX_MS = frozenset((0, 20, 30))
GTA_VIDEO_KBPS = frozenset((10000, 12000, 15000, 18000, 20000, 22000, 25000, 28000, 30000, 35000))
DEVELOPER_VIDEO_KBPS = frozenset((12000, 15000, 18000, 20000, 22000, 25000))
WINDOWS_REDIST_ASSETS = {
    "vcredist_2010_x86.exe": "67313b3d1bc86e83091e8de22981f14968f1a7fb12eb7ad467754c40cd94cc3d",
    "vcredist_2010_x64.exe": "cc7ec044218c72a9a15fca2363baed8fc51095ee3b2a7593476771f9eba3d223",
    "VC_redist.x86.exe": "0c09f2611660441084ce0df425c51c11e147e6447963c3690f97e0b25c55ed64",
    "VC_redist.x64.exe": "cc0ff0eb1dc3f5188ae6300faef32bf5beeba4bdd6e8e445a9184072096b713b",
    "directx_Jun2010_redist.exe": "053f76dcbb28802e23341b6a787e3b0791c0fa5c8d4d011b1044172dbf89c73b",
}


def cs2_media_profile():
    """Read the CS2 canary controls without changing the GOLDEN defaults."""
    values = {}
    for name, default, allowed in (
            ("PCG_CS2_VIDEO_KBPS", 5000, CS2_VIDEO_KBPS),
            ("PCG_CS2_VIDEO_FEC_PERCENT", 10, (0, 10, 20)),
            ("PCG_CS2_AUDIO_KBPS", 64, CS2_AUDIO_KBPS),
            ("PCG_CS2_AUDIO_FRAME_MS", 20, CS2_AUDIO_FRAME_MS),
            ("PCG_CS2_PLAYOUT_MAX_MS", 0, CS2_PLAYOUT_MAX_MS),
            ("PCG_CS2_SEPARATE_AUDIO_SYNC", 0, (0, 1)),
            ("PCG_CS2_WIDTH", 1920, (1920, 2560)),
            ("PCG_CS2_HEIGHT", 1080, (1080, 1440))):
        raw = os.environ.get(name, str(default))
        if not raw.isdecimal() or int(raw) not in allowed:
            raise ValueError(f"Invalid {name}")
        values[name] = int(raw)
    if (values["PCG_CS2_WIDTH"], values["PCG_CS2_HEIGHT"]) not in ((1920, 1080), (2560, 1440)):
        raise ValueError("Unsupported CS2 resolution")
    return values


def gta_media_profile():
    """Read the canary GTA media profile while preserving the 1080p default."""
    values = {}
    for name, default, allowed in (
            ("PCG_GTA_VIDEO_KBPS", 5000, GTA_VIDEO_KBPS | {5000}),
            ("PCG_GTA_VIDEO_FEC_PERCENT", 10, (0, 10, 20)),
            ("PCG_GTA_AUDIO_KBPS", 64, (64, 96, 128, 160, 192)),
            ("PCG_GTA_AUDIO_FRAME_MS", 20, (10, 20)),
            ("PCG_GTA_PLAYOUT_MAX_MS", 0, (0, 10, 20, 30)),
            ("PCG_GTA_WIDTH", 1920, (1920, 2560)),
            ("PCG_GTA_HEIGHT", 1080, (1080, 1440))):
        raw = os.environ.get(name, str(default))
        if not raw.isdecimal() or int(raw) not in allowed:
            raise ValueError(f"Invalid {name}")
        values[name] = int(raw)
    if (values["PCG_GTA_WIDTH"], values["PCG_GTA_HEIGHT"]) not in (
            (1920, 1080), (2560, 1440)):
        raise ValueError("Unsupported GTA resolution")
    return {
        "PCG_CS2_VIDEO_KBPS": values["PCG_GTA_VIDEO_KBPS"],
        "PCG_CS2_VIDEO_FEC_PERCENT": values["PCG_GTA_VIDEO_FEC_PERCENT"],
        "PCG_CS2_AUDIO_KBPS": values["PCG_GTA_AUDIO_KBPS"],
        "PCG_CS2_AUDIO_FRAME_MS": values["PCG_GTA_AUDIO_FRAME_MS"],
        "PCG_CS2_PLAYOUT_MAX_MS": values["PCG_GTA_PLAYOUT_MAX_MS"],
        "PCG_CS2_WIDTH": values["PCG_GTA_WIDTH"],
        "PCG_CS2_HEIGHT": values["PCG_GTA_HEIGHT"],
    }


def developer_media_profile():
    """Low-latency 1080p60 developer desktop profile."""
    values = {}
    for name, default, allowed in (
            ("PCG_DEVELOPER_VIDEO_KBPS", 20000, DEVELOPER_VIDEO_KBPS),
            ("PCG_DEVELOPER_VIDEO_FEC_PERCENT", 10, (0, 10, 20)),
            ("PCG_DEVELOPER_AUDIO_KBPS", 128, (64, 96, 128, 160, 192)),
            ("PCG_DEVELOPER_AUDIO_FRAME_MS", 10, (10, 20)),
            ("PCG_DEVELOPER_PLAYOUT_MAX_MS", 20, (0, 10, 20, 30))):
        raw = os.environ.get(name, str(default))
        if not raw.isdecimal() or int(raw) not in allowed:
            raise ValueError(f"Invalid {name}")
        values[name] = int(raw)
    return {
        "width": 1920,
        "height": 1080,
        "video_kbps": values["PCG_DEVELOPER_VIDEO_KBPS"],
        "fec_percent": values["PCG_DEVELOPER_VIDEO_FEC_PERCENT"],
        "audio_kbps": values["PCG_DEVELOPER_AUDIO_KBPS"],
        "audio_frame_ms": values["PCG_DEVELOPER_AUDIO_FRAME_MS"],
        "playout_max_ms": values["PCG_DEVELOPER_PLAYOUT_MAX_MS"],
    }


class WindowsSender:
    def __init__(self, runtime, username, egress, *, app_id=3240220, ice_port_range=None,
                 developer=False):
        if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", username) or (
                developer and username != "pcg-dev"):
            raise ValueError("Expected the limited Windows username")
        if (not isinstance(egress, IPv4Network) or egress.prefixlen != 30
                or not egress.subnet_of(IPv4Network("172.31.0.0/16"))):
            raise ValueError("Expected the lease egress subnet")
        self.runtime = runtime
        self.username = username
        self.egress = egress
        if app_id not in CATALOG_APP_IDS:
            raise ValueError("Unsupported Windows catalog title")
        if ice_port_range is not None:
            if (not isinstance(ice_port_range, tuple) or len(ice_port_range) != 2
                    or any(type(port) is not int for port in ice_port_range)
                    or not 1024 <= ice_port_range[0] <= ice_port_range[1] <= 65535):
                raise ValueError("Invalid WebRTC UDP port range")
        self.app_id = app_id
        self.developer = developer
        self.game = game(app_id)
        self.ice_port_range = ice_port_range

    def invoke(self, code, *, boot_timeout=20, command_timeout=25):
        command = "$ErrorActionPreference='Stop';" + code
        with ready_agent(self.runtime.sockets / "agent.sock", timeout=boot_timeout) as send:
            return powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                                     "-Command", command], timeout=command_timeout)

    def _ensure_script_bundle(self, names):
        scripts = Path(__file__).with_name("guest") / "windows"
        contents = {name: (scripts / name).read_bytes() for name in names}
        identity = sha256(b"".join(
            name.encode() + b"\0" + content for name, content in sorted(contents.items()))).hexdigest()
        bundle = sha256("\0".join(sorted(names)).encode()).hexdigest()[:16]
        marker = SCRIPTS / f"bundle-{bundle}.sha256"
        name_list = ", ".join(f"'{name}'" for name in sorted(names))
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            current = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", rf"""
$root = '{SCRIPTS}'
$names = @({name_list})
$missing = @($names | Where-Object {{ !(Test-Path -LiteralPath (Join-Path $root $_) -PathType Leaf) }})
$marker = '{marker}'
if ($missing.Count -eq 0 -and (Test-Path -LiteralPath $marker -PathType Leaf)) {{
    Get-Content -LiteralPath $marker -Raw
}} else {{
    'MISSING'
}}
"""], timeout=15)
            if current.strip() != identity:
                for name, content in contents.items():
                    WindowsSaveQga._write(send, SCRIPTS / name, content)
                WindowsSaveQga._write(send, marker, identity.encode("ascii"))
        return identity

    def _ensure_redistributables(self):
        """Stage signed Microsoft runtimes in the guest once per system image."""
        root = Path("/var/lib/pcg-windows-catalog/assets/redist")
        identity = sha256("\0".join(
            f"{name}={digest}"
            for name, digest in sorted(WINDOWS_REDIST_ASSETS.items())
        ).encode("ascii")).hexdigest()
        bundle = SCRIPTS / "WindowsRedist"
        marker = SCRIPTS / f"redist-bundle-{identity}.sha256"
        assets = {}
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
                              f"$null = [IO.Directory]::CreateDirectory('{bundle}')"], timeout=15)
            current = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", rf"""
$root = '{bundle}'
$marker = '{marker}'
if ((Test-Path -LiteralPath $marker -PathType Leaf) -and
        [IO.File]::ReadAllText($marker).Trim() -ceq '{identity}') {{
    'READY'
}} else {{
    'MISSING'
}}
"""], timeout=20)
            if current.strip() == "READY":
                return
            for name, expected in WINDOWS_REDIST_ASSETS.items():
                path = root / name
                metadata = path.lstat()
                content = path.read_bytes()
                if (not path.is_file() or path.is_symlink() or metadata.st_mode & 0o022
                        or sha256(content).hexdigest() != expected):
                    raise RuntimeError(f"Invalid Windows redistributable asset {name}")
                assets[name] = content
            for name, content in assets.items():
                target = bundle / name
                current = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", rf"""
if (Test-Path -LiteralPath '{target}' -PathType Leaf) {{
    (Get-FileHash -LiteralPath '{target}' -Algorithm SHA256).Hash.ToLower()
}}
"""], timeout=30)
                if current.strip() != WINDOWS_REDIST_ASSETS[name]:
                    WindowsSaveQga._write(send, target, content)
            WindowsSaveQga._write(send, marker, identity.encode("ascii"))

    def ensure_steam_client_service(self):
        """Keep the machine-wide Steam service in sync with the portable client."""
        result = self.invoke(rf"""
try {{
    $ErrorActionPreference = 'Stop'
    . '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
    $root = Get-CustomerSteamRoot
    $source = Join-Path $root 'bin\steamservice.exe'
    $installed = 'C:\Program Files (x86)\Common Files\Steam\SteamService.exe'
    if (!(Test-Path -LiteralPath $source -PathType Leaf)) {{
        throw 'Portable Steam service source is missing.'
    }}
    $sourceSignature = Get-AuthenticodeSignature -LiteralPath $source
    if ($sourceSignature.Status -ne 'Valid' -or
            $sourceSignature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {{
        throw 'Portable Steam service is not signed by Valve.'
    }}
    $sourceHash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()
    $installedHash = if (Test-Path -LiteralPath $installed -PathType Leaf) {{
        (Get-FileHash -LiteralPath $installed -Algorithm SHA256).Hash.ToLowerInvariant()
    }} else {{ '' }}
    if ($sourceHash -cne $installedHash) {{
        $service = Get-Service -Name 'Steam Client Service' -ErrorAction SilentlyContinue
        if ($service -and $service.Status -ne 'Stopped') {{
            Stop-Service -Name 'Steam Client Service' -Force
        }}
        $process = Start-Process -FilePath $source -ArgumentList '/install' `
            -PassThru -WindowStyle Hidden
        if (!$process.WaitForExit(60000)) {{
            Stop-Process -InputObject $process -Force
            throw 'Steam Client Service update timed out.'
        }}
        if ($process.ExitCode -ne 0) {{
            throw "Steam Client Service update failed with $($process.ExitCode)."
        }}
        $installedHash = (Get-FileHash -LiteralPath $installed -Algorithm SHA256).Hash.ToLowerInvariant()
    }}
    $service = Get-CimInstance Win32_Service -Filter "Name='Steam Client Service'"
    if (!$service -or $sourceHash -cne $installedHash -or
            $service.PathName -notmatch 'Common Files\\Steam\\steamservice\.exe') {{
        throw 'Steam Client Service does not match the portable client.'
    }}
    'STEAM_CLIENT_SERVICE_READY:' + $sourceHash
}} catch {{
    'STEAM_CLIENT_SERVICE_ERROR: ' + $_.Exception.Message
}}
""", command_timeout=120)
        if not result.startswith("STEAM_CLIENT_SERVICE_READY:"):
            raise RuntimeError(result)
        return True

    def synchronize_clock(self):
        tolerance_ns = 5_000_000_000
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            if abs(send("guest-get-time", {}) - time_ns()) <= tolerance_ns:
                return
            send("guest-set-time", {"time": time_ns()})
            if abs(send("guest-get-time", {}) - time_ns()) > tolerance_ns:
                raise RuntimeError("The Windows guest clock did not synchronize with the host")

    def configure(self):
        egress_mac = self.runtime.egress_mac
        if not egress_mac or not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", egress_mac):
            raise ValueError("Invalid lease egress NIC")
        result = self.invoke(rf"""
try {{
$managedMacs = @('{MEDIA_MAC.replace(":", "")}', '{egress_mac.replace(":", "")}')
function Set-SeatNic($Mac, $Address, $Prefix, $Gateway) {{
    $target = $Mac -replace '[:-]', ''
    for ($attempt=0; $attempt -lt 12; ++$attempt) {{
        $visible = @(Get-NetAdapter)
        $adapters = @($visible | Where-Object {{ ($_.MacAddress -replace '[:-]', '') -eq $target }})
        if ($adapters.Count) {{ break }}
        if ($attempt -eq 1) {{ & "$env:SystemRoot\System32\pnputil.exe" /scan-devices | Out-Null }}
        Start-Sleep -Seconds 1
    }}
    if ($adapters.Count -ne 1) {{
        $hardware = @(Get-PnpDevice -PresentOnly | Where-Object {{
            $_.InstanceId -like 'PCI\VEN_1AF4*' -and $_.FriendlyName -match 'Network|Ethernet'
        }})
        throw "Expected one lease adapter $Mac, found $($adapters.Count). Visible MACs: $($visible.MacAddress -join ','). VirtIO network devices: $($hardware.Status -join ',')."
    }}
    $index = $adapters[0].IfIndex
    $ip = @{{InterfaceIndex=$index; AddressFamily='IPv4'; IPAddress=$Address; PolicyStore='ActiveStore'}}
    if (!(Get-NetIPAddress @ip -ErrorAction SilentlyContinue)) {{
        try {{ New-NetIPAddress @ip -PrefixLength $Prefix | Out-Null }}
        catch {{
            if (!(Get-NetIPAddress @ip -ErrorAction SilentlyContinue)) {{
                $originalError = $_.Exception.Message
                $removed = $false
                $installed = @(Get-NetAdapter -IncludeHidden)
                foreach ($store in @('PersistentStore', 'ActiveStore')) {{
                    $lookup = @{{AddressFamily='IPv4'; IPAddress=$Address; PolicyStore=$store; IncludeAllCompartments=$true}}
                    $entries = @(Get-NetIPAddress @lookup -ErrorAction SilentlyContinue)
                    foreach ($entry in $entries) {{
                        if ($store -eq 'ActiveStore' -and $entry.InterfaceIndex -eq $index) {{ continue }}
                        $other = $installed | Where-Object IfIndex -eq $entry.InterfaceIndex
                        if ($entry.InterfaceIndex -ne $index -and $other.Status -contains 'Up' -and
                            ($other.MacAddress -replace '[:-]', '') -notin $managedMacs) {{
                            throw 'The lease address is already in use by an unmanaged active adapter.'
                        }}
                        Remove-NetIPAddress @lookup -InterfaceIndex $entry.InterfaceIndex -Confirm:$false
                        $removed = $true
                    }}
                }}
                if (!$removed) {{ throw ('Lease address: ' + $originalError) }}
                if (!(Get-NetIPAddress @ip -ErrorAction SilentlyContinue)) {{
                    New-NetIPAddress @ip -PrefixLength $Prefix | Out-Null
                }}
            }}
        }}
    }}
    if ($Gateway) {{
        $route = @{{InterfaceIndex=$index; AddressFamily='IPv4'; DestinationPrefix='0.0.0.0/0';
                   NextHop=$Gateway; PolicyStore='ActiveStore'}}
        if (!(Get-NetRoute @route -ErrorAction SilentlyContinue)) {{
            try {{ New-NetRoute @route | Out-Null }}
            catch {{
                if (!(Get-NetRoute @route -ErrorAction SilentlyContinue)) {{
                    throw ('Lease default route: ' + $_.Exception.Message)
                }}
            }}
        }}
        Set-DnsClientServerAddress -InterfaceIndex $index -ServerAddresses @('1.1.1.1','9.9.9.9')
    }}
}}
Set-SeatNic '{MEDIA_MAC.replace(':', '-')}' '{GUEST_ADDRESS}' 24 $null
Set-SeatNic '{egress_mac.replace(':', '-')}' '{self.egress.network_address + 2}' 30 '{self.egress.network_address + 1}'
'NETWORK_READY'
}} catch {{
    'WINDOWS_NETWORK_ERROR: ' + $_.Exception.Message
}}
""", boot_timeout=100, command_timeout=45)
        if result.startswith("WINDOWS_NETWORK_ERROR: "):
            raise RuntimeError(result)
        return result == "NETWORK_READY"

    def install_capture_scripts(self, *, story_mode=False):
        names = ("Control-CustomerGta.ps1", "Get-CustomerStreamWindow.ps1", "QAPilotSendInput.cs",
                 "PilotGst.cs", "Test-GameCapture.ps1", "Test-QAWebRtc.ps1",
                 "Run-QAPilotInput.ps1", "Start-QAGame.ps1",
                 "Get-CustomerSteamRoot.ps1", "Observe-CustomerWindow.ps1", "Start-CS2Gsi.ps1",
                 "CustomerConsole.cs")
        if self.app_id != 3240220:
            # The on-demand golden predates these process and console owner checks.
            names += ("Get-QAGameImage.ps1", "CustomerConsole.cs")
        scripts = Path(__file__).with_name("guest") / "windows"
        identity = sha256(b"".join(
            name.encode() + b"\0" + (scripts / name).read_bytes()
            for name in sorted(names)
        )).hexdigest()
        state = (identity, story_mode, self.app_id)
        if getattr(self.runtime, "capture_scripts_state", None) == state:
            return
        self._ensure_script_bundle(names)
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            mode = SCRIPTS / "story-mode"
            if story_mode:
                WindowsSaveQga._write(send, mode, b"Story Mode\n")
            else:
                powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
                                  f"[IO.File]::Delete('{mode}')"])
        self.runtime.capture_scripts_state = state

    def install_developer_scripts(self):
        names = (
            "Test-QAWebRtc.ps1", "Run-DeveloperDesktop.ps1",
            "QAPilotSendInput.cs", "PilotGst.cs", "CustomerConsole.cs",
            "Test-QAGraphics.ps1", "Get-CustomerSteamRoot.ps1",
            "Enable-QAPilotAutologon.ps1", "Provision-DeveloperAdmin.ps1",
            "Prepare-DeveloperLibraries.ps1", "Switch-PortableSeatConsole.ps1",
            "Set-PortableSeatProfile.ps1", "Initialize-DeveloperProfile.ps1",
        )
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            powershell(send, [
                "-NoProfile", "-NonInteractive", "-Command",
                f"$null=[IO.Directory]::CreateDirectory('{SCRIPTS}')",
            ], timeout=30)
        identity = self._ensure_script_bundle(names)
        state = (identity, "developer")
        if getattr(self.runtime, "developer_scripts_state", None) == state:
            return
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            mode = SCRIPTS / "story-mode"
            powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
                              f"[IO.File]::Delete('{mode}')"])
        self.runtime.developer_scripts_state = state

    def prepare_gta_prerequisites(self):
        name = "Prepare-GtaPrerequisites.ps1"
        script = Path(__file__).with_name("guest") / "windows" / name
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            WindowsSaveQga._write(send, SCRIPTS / name, script.read_bytes())
            command = f"try {{ & '{SCRIPTS / name}' }} catch {{ 'GTA_PREREQUISITES_ERROR: ' + $_.Exception.Message }}"
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                                       "RemoteSigned", "-Command", command], timeout=210)
        if result.startswith("GTA_PREREQUISITES_ERROR: "):
            raise RuntimeError(result)
        if result != "GTA_PREREQUISITES_READY":
            raise RuntimeError("The Windows guest did not verify the GTA prerequisites")

    def prepare_gta_steam_update(self):
        """Make Steam update GTA Enhanced immediately instead of scheduling it.

        The sealed library is immutable, so Steam has no per-user play history
        for the title and the new global scheduler delays the depot 1899671
        (Rockstar Launcher) update by days. Patching the shared manifest to
        high-priority auto-update and disabling the download-window restriction
        before Steam starts makes the official client update the title on
        launch rather than scheduling it for later. This does not modify DRM,
        licensing, authentication or the official update path.
        """
        if self.app_id != 3240220:
            raise ValueError("Steam update preparation is only valid for GTA Enhanced")
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                "RemoteSigned", "-Command", rf"""
$ErrorActionPreference = 'Stop'
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$steamRoot = Get-CustomerSteamRoot
$manifestPath = 'G:\SteamLibrary\steamapps\appmanifest_3240220.acf'
$manifest = Get-Item -LiteralPath $manifestPath -Force
if ($manifest.PSIsContainer -or ($manifest.Attributes -band [IO.FileAttributes]::ReparsePoint)) {{
    throw 'The Enhanced library manifest path is invalid.'
}}
$text = [IO.File]::ReadAllText($manifestPath)
$patched = [regex]::Replace($text, '"AutoUpdateBehavior"\s+"[0-9]+"', '"AutoUpdateBehavior"       "2"')
$patched = [regex]::Replace($patched, '"AllowOtherDownloadsWhileRunning"\s+"[0-9]+"', '"AllowOtherDownloadsWhileRunning"      "1"')
$patched = [regex]::Replace($patched, '"ScheduledAutoUpdate"\s+"[0-9]+"', '"ScheduledAutoUpdate"       "0"')
if ($patched -cnotmatch '"AutoUpdateBehavior"\s+"2"') {{
    throw 'The Enhanced manifest did not accept the high-priority update behavior.'
}}
if ($patched -ne $text) {{
    [IO.File]::WriteAllText($manifestPath, $patched, [Text.UTF8Encoding]::new($false))
}}
$configDir = Join-Path $steamRoot 'config'
$configPath = Join-Path $configDir 'config.vdf'
if (!(Test-Path -LiteralPath $configPath -PathType Leaf)) {{
    $null = [IO.Directory]::CreateDirectory($configDir)
    $config = @"
"InstallConfigStore"
{{
    "Software"
    {{
        "Valve"
        {{
            "Steam"
            {{
                "AutoUpdateWindowEnabled"       "0"
                "DownloadThrottleKbps"          "0"
                "AllowDownloadsDuringGameplay"  "1"
            }}
        }}
    }}
}}
"@
    [IO.File]::WriteAllText($configPath, $config, [Text.UTF8Encoding]::new($false))
}}
# Pre-create the Windows Firewall rules for the portable Steam client so the
# first Steam bind does not surface the interactive 'Allow access' prompt and
# stall the Rockstar entitlement handoff.
foreach ($binary in @(
        (Join-Path $steamRoot 'steam.exe'),
        (Join-Path $steamRoot 'bin\cef\cef.win64\steamwebhelper.exe'))) {{
    if (!(Test-Path -LiteralPath $binary -PathType Leaf)) {{ continue }}
    $ruleName = 'CloudGaming ' + [IO.Path]::GetFileNameWithoutExtension($binary)
    foreach ($direction in @('Inbound', 'Outbound')) {{
        $existing = Get-NetFirewallRule -DisplayName ($ruleName + ' ' + $direction) -ErrorAction SilentlyContinue
        if (!$existing) {{
            New-NetFirewallRule -DisplayName ($ruleName + ' ' + $direction) `
                -Direction $direction -Program $binary -Action Allow -Profile Any | Out-Null
        }}
    }}
}}
'GTA_STEAM_UPDATE_READY'
"""], timeout=45)
        if result != "GTA_STEAM_UPDATE_READY":
            raise RuntimeError(f"Windows did not prepare the Steam update ({result[-240:]})")

    def trigger_gta_update(self):
        """Queue the GTA Enhanced content update without launching the game."""
        if self.app_id != 3240220:
            raise ValueError("Steam update trigger is only valid for GTA Enhanced")
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            result = launch_receipt(send, rf"""
$principal = Get-LocalUser -Name '{self.username}'
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$steam = Join-Path (Get-CustomerSteamRoot) 'steam.exe'
$signature = Get-AuthenticodeSignature -LiteralPath $steam
if ($signature.Status -ne 'Valid' -or
    $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {{
    throw 'The installed Steam executable did not pass Valve signature verification.'
}}
Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
[CustomerConsole]::Run($principal.SID.Value, $steam, 'steam://install/3240220', 0) | Out-Null
'GTA_UPDATE_QUEUED'
""")
        if result != "GTA_UPDATE_QUEUED":
            raise RuntimeError(f"Steam did not queue the GTA update ({result[-240:]})")

    def revert_gta_sdk_manifest(self):
        """Restore the known-good Rockstar SDK install script after the depot
        update. The 1899671 depot refresh ships a newer Launcher/Social Club
        SDK whose first-run service breaks the Steam entitlement handoff. The
        older, previously-qualified SDK already installed on C: keeps working,
        so point Steam's RunningInstallScript back at those HasRunKey
        versions instead of installing the newer broken ones.
        """
        if self.app_id not in (271590, 3240220):
            raise ValueError("SDK manifest revert is only valid for GTA Legacy/Enhanced")
        asset_name = ("gta-legacy-271590-installscript-sdk.vdf" if self.app_id == 271590
                      else "gta-enhanced-25971420-installscript-sdk.vdf")
        asset = Path(__file__).with_name("guest") / "windows" / asset_name
        content = asset.read_bytes()
        if not content.startswith(b'"InstallScript"'):
            raise RuntimeError("The sealed legacy SDK install script is invalid")
        game_dir = ("Grand Theft Auto V" if self.app_id == 271590
                    else "Grand Theft Auto V Enhanced")
        target = rf"G:\SteamLibrary\steamapps\common\{game_dir}\installscript_sdk.vdf"
        manifest_target = rf"G:\SteamLibrary\steamapps\appmanifest_{self.app_id}.acf"
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            WindowsSaveQga._write(send, SCRIPTS / "installscript-sdk-legacy.vdf", content)
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", rf"""
$ErrorActionPreference = 'Stop'
$source = '{SCRIPTS}\installscript-sdk-legacy.vdf'
$target = '{target}'
$item = Get-Item -LiteralPath $target -Force
if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {{
    throw 'The GTA SDK install script path is invalid.'
}}
[IO.File]::Copy($source, $target, $true)
if ((Get-FileHash -LiteralPath $target).Hash -ne (Get-FileHash -LiteralPath $source).Hash) {{
    throw 'The legacy SDK install script did not copy.'
}}
$manifestPath = '{manifest_target}'
if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {{
    $manifest = [IO.File]::ReadAllText($manifestPath)
    # Pin the Rockstar SDK depot (1899671) back to the qualified manifest so
    # Steam does not re-download the newer broken Social Club/Launcher during
    # the first -applaunch. The qualified manifest id/size match the Enhanced
    # sealed acf and the installscript_sdk.vdf written above.
    $pinned = $manifest.Replace('4635231945872575760', '1485889209049850950')
    $pinned = $pinned.Replace('285697072', '283148848')
    $pinned = [regex]::Replace($pinned, '("BytesToDownload"\s*)"[0-9]+"', '${1}"0"')
    $pinned = [regex]::Replace($pinned, '("BytesToStage"\s*)"[0-9]+"', '${1}"0"')
    $pinned = [regex]::Replace($pinned, '("BytesStaged"\s*)"[0-9]+"', '${1}"0"')
    if ($pinned -eq $manifest) {{
        throw 'The GTA SDK depot manifest did not accept the qualified pin.'
    }}
    [IO.File]::WriteAllText($manifestPath, $pinned, [Text.UTF8Encoding]::new($false))
}}
'GTA_SDK_REVERTED'
"""], timeout=30)
        if result != "GTA_SDK_REVERTED":
            raise RuntimeError(f"Windows did not restore the legacy SDK install script ({result[-200:]})")

    def observe(self):
        result = self.invoke(rf"""
if ({self.app_id} -ne 3240220 -or (Test-Path -LiteralPath '{SCRIPTS}\portable-steam')) {{
    . '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
    $steamRoot = Get-CustomerSteamRoot
    $manifestPath = '{SCRIPTS}\capture-executables.json'
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $paths = @{{steam='steam.exe'; steamwebhelper='bin\cef\cef.win64\steamwebhelper.exe'}}
    $changed = $false
    foreach ($name in $paths.Keys) {{
        $candidate = Join-Path $steamRoot $paths[$name]
        if (!(Test-Path -LiteralPath $candidate -PathType Leaf)) {{ continue }}
        $file = Get-Item -LiteralPath $candidate -Force
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) {{ throw 'Unexpected Steam binary link' }}
        $hash = (Get-FileHash -LiteralPath $candidate).Hash
        $entry = $manifest.PSObject.Properties[$name].Value
        if (!$entry) {{
            # A stale manifest may lack a newly installed Steam component.
            # Only add it when the binary carries a valid Valve signature;
            # anything else fails closed.
            $signature = Get-AuthenticodeSignature -LiteralPath $candidate
            if ($signature.Status -ne 'Valid' -or
                $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {{
                throw 'Unapproved Steam binary without a capture manifest entry'
            }}
            $manifest | Add-Member -NotePropertyName $name -NotePropertyValue @{{sha256=$hash}} -Force
            $entry = $manifest.PSObject.Properties[$name].Value
            $changed = $true
        }}
        if ($entry.sha256 -ne $hash) {{
            $signature = Get-AuthenticodeSignature -LiteralPath $candidate
            if ($signature.Status -ne 'Valid' -or
                $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {{
                throw 'Steam portable update failed signature verification'
            }}
            $entry.sha256 = $hash
            $changed = $true
        }}
    }}
    if ($changed) {{
        $next = $manifestPath + '.portable.new'
        [IO.File]::WriteAllText($next, ($manifest | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))
        [IO.File]::Replace($next, $manifestPath, [NullString]::Value)
    }}
}}
Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
$seat = (Get-LocalUser -Name '{self.username}').SID.Value
$action = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "{SCRIPTS}\\Observe-CustomerWindow.ps1" -AppId {self.app_id}'
[CustomerConsole]::Run($seat, '{POWERSHELL}', $action, 45000)
""", command_timeout=65)
        if result not in ("10", "11", "12", "14", "15"):
            raise RuntimeError("The customer window observer could not verify its configuration")
        self.auth_window = {"11": "sign-in", "14": "steam-agreement", "15": "rockstar"}.get(result)
        return "game" if result == "10" else "auth" if self.auth_window else None

    def steam_authenticated(self):
        return self.invoke(rf"""
$seat = Get-LocalUser -Name '{self.username}'
$state = Get-ItemProperty -LiteralPath ('Registry::HKEY_USERS\' + $seat.SID.Value + '\Software\Valve\Steam\ActiveProcess') -ErrorAction SilentlyContinue
$steam = if ($state -and $state.pid) {{
    Get-CimInstance Win32_Process -Filter ('ProcessId = ' + [int]$state.pid)
}}
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$expected = Join-Path (Get-CustomerSteamRoot) 'steam.exe'
if ($state -and $state.ActiveUser -and $steam -and $steam.SessionId -ne 0 -and
    $steam.ExecutablePath -eq $expected -and
    (Invoke-CimMethod -InputObject $steam -MethodName GetOwnerSid).Sid -eq $seat.SID.Value) {{
    'AUTHENTICATED'
}} else {{
    'WAITING'
}}
""") == "AUTHENTICATED"

    def game_running(self):
        if self.app_id != 3240220:
            spec = self.game
            result = self.invoke(rf"""
$principal = Get-LocalUser -Name '{self.username}'
Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
if (![CustomerConsole]::IsOwnedBy($principal.SID.Value)) {{ 'CONSOLE_UNVERIFIED'; return }}
. '{SCRIPTS}\Get-QAGameImage.ps1'
$game = '{spec.executable_path}'
foreach ($process in Get-CimInstance Win32_Process -Filter "Name='{spec.process_name}.exe'") {{
    if ($process.SessionId -ne 0 -and [QAGameImage]::Path($process.ProcessId) -eq $game -and
        [QAGameImage]::OwnerSid($process.ProcessId) -eq $principal.SID.Value) {{ 'RUNNING'; return }}
}}
'NOT_RUNNING'
""")
            if result not in ("RUNNING", "NOT_RUNNING"):
                raise RuntimeError("The game process check could not verify the interactive Windows seat")
            return result == "RUNNING"
        return self.invoke(r"""
$game = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
if (Get-CimInstance Win32_Process -Filter "Name='GTA5_Enhanced.exe'" |
    Where-Object { $_.SessionId -ne 0 -and $_.ExecutablePath -eq $game }) { 'RUNNING' }
""") == "RUNNING"

    def wait_for_gta_content(self, *, timeout=480):
        """Keep an update or content check off the interactive stream surface."""
        if self.app_id != 3240220:
            raise ValueError("GTA content preflight requires AppID 3240220")
        command = rf"""
$principal = Get-LocalUser -Name '{self.username}'
Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$steamRoot = Get-CustomerSteamRoot
$steamExe = Join-Path $steamRoot 'steam.exe'
$game = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
$manifestPath = 'G:\SteamLibrary\steamapps\appmanifest_3240220.acf'
$contentLog = Join-Path $steamRoot 'logs\content_log.txt'
$consoleLog = Join-Path $steamRoot 'logs\console_log.txt'
$timer = [Diagnostics.Stopwatch]::StartNew()
$lastState = ''
$updateTriggered = $false
while ($timer.Elapsed.TotalSeconds -lt {int(timeout)}) {{
    $running = @(Get-CimInstance Win32_Process -Filter "Name='GTA5_Enhanced.exe'" |
        Where-Object {{
            $_.SessionId -ne 0 -and $_.ExecutablePath -ceq $game -and
            (Invoke-CimMethod -InputObject $_ -MethodName GetOwnerSid).Sid -eq $principal.SID.Value
        }})
    if ($running.Count -gt 1) {{
        'GTA_CONTENT_ERROR:multiple-processes'
        return
    }}
    if ($running.Count -eq 1) {{
        'GTA_CONTENT_GAME_OBSERVED'
        return
    }}
    if (Test-Path -LiteralPath $contentLog -PathType Leaf) {{
        $stateLines = @(Get-Content -LiteralPath $contentLog -Tail 2000 |
            Where-Object {{ $_ -match 'AppID\s+3240220\s+state changed\s*:' }})
        if ($stateLines.Count) {{ $lastState = $stateLines[-1] }}
    }}
    if (!$updateTriggered -and $lastState -match '(?i)update required|update delayed') {{
        $signature = Get-AuthenticodeSignature -LiteralPath $steamExe
        if ($signature.Status -ne 'Valid' -or
            $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {{
            throw 'The installed Steam executable did not pass Valve signature verification.'
        }}
        [CustomerConsole]::Run($principal.SID.Value, $steamExe, 'steam://install/3240220', 0) | Out-Null
        $updateTriggered = $true
    }}
    $terminal = if ($lastState -match '(?i)(no licenses|missing license|update failed|disk write error|content file locked)') {{
        'content-error'
    }} elseif (Test-Path -LiteralPath $consoleLog -PathType Leaf) {{
        $consoleTail = @(Get-Content -LiteralPath $consoleLog -Tail 120)
        if ($consoleTail -match '(?i)(no licenses|missing license|update failed|disk write error|failed to launch)') {{
            'launch-error'
        }} else {{ $null }}
    }} else {{ $null }}
    if ($terminal) {{
        ('GTA_CONTENT_ERROR:' + $terminal)
        return
    }}
    $pending = $lastState -match '(?i)(update required|update queued|update running|update started|reconfiguring|verifying installed|verifying staged|preallocating|downloading|staging|committing)'
    if (!$pending -and $timer.Elapsed.TotalSeconds -ge 8) {{
        $flags = 0
        $toDownload = 0
        $downloaded = 0
        if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {{
            $text = [IO.File]::ReadAllText($manifestPath)
            $m = [regex]::Match($text, '"StateFlags"\s+"([0-9]+)"')
            if ($m.Success) {{ $flags = [int64]$m.Groups[1].Value }}
            $m = [regex]::Match($text, '"BytesToDownload"\s+"([0-9]+)"')
            if ($m.Success) {{ $toDownload = [int64]$m.Groups[1].Value }}
            $m = [regex]::Match($text, '"BytesDownloaded"\s+"([0-9]+)"')
            if ($m.Success) {{ $downloaded = [int64]$m.Groups[1].Value }}
        }}
        if (($flags -band 4) -and !($flags -band 2) -and
                ($toDownload -eq 0 -or $downloaded -ge $toDownload)) {{
            ('GTA_CONTENT_READY:' + $flags + ':' + $downloaded + '/' + $toDownload)
            return
        }}
    }}
    Start-Sleep -Seconds 1
}}
('GTA_CONTENT_TIMEOUT:' + $lastState)
"""
        result = self.invoke(command, command_timeout=timeout + 30)
        if result.startswith("GTA_CONTENT_ERROR:"):
            raise RuntimeError(result)
        if result not in ("GTA_CONTENT_GAME_OBSERVED",) and not result.startswith(
                "GTA_CONTENT_READY:"):
            raise RuntimeError(result or "GTA content preflight returned no receipt")
        return result

    def launch_authenticated_game(self, *, use_cs2_uri=False):
        # Steam may discard the initial -applaunch while its sign-in window
        # is open. Send the same launch command after Steam reports a user.
        if self.app_id != 3240220:
            if not self.steam_authenticated():
                return "WAITING_FOR_STEAM"
            if self.game_running():
                return "ALREADY_LAUNCHING"
            arguments = (f"steam://run/{self.app_id}" if use_cs2_uri
                         else f"-applaunch {self.app_id}")
            receipt = "CS2_LAUNCH_DISPATCHED" if self.app_id == 730 else "STEAM_LAUNCH_DISPATCHED"
            with ready_agent(self.runtime.sockets / "agent.sock") as send:
                result = launch_receipt(send, rf"""
$principal = Get-LocalUser -Name '{self.username}'
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$steam = Get-Item -LiteralPath (Join-Path (Get-CustomerSteamRoot) 'steam.exe')
$signature = Get-AuthenticodeSignature -LiteralPath $steam.FullName
if (($steam.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    $signature.Status -ne 'Valid' -or
    $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {{
    throw 'The CS2 launcher requires a signed Steam executable.'
}}
$console = Join-Path (Get-CustomerSteamRoot) 'logs\console_log.txt'
$action = Get-Content -LiteralPath $console -Tail 100 -ErrorAction SilentlyContinue |
    Where-Object {{ $_ -match ('GameAction \[AppID {self.app_id}, ActionID \d+\]') }} |
    Select-Object -Last 1
if ($action -match '^\[(?<when>\d{{4}}-\d{{2}}-\d{{2}} \d{{2}}:\d{{2}}:\d{{2}})\].*LaunchApp waiting for user response to ShowEula') {{
    $when = [DateTime]::ParseExact($Matches.when,'yyyy-MM-dd HH:mm:ss',[Globalization.CultureInfo]::InvariantCulture)
    if ((Get-Date) - $when -lt [TimeSpan]::FromSeconds(45)) {{ 'ALREADY_LAUNCHING'; return }}
}}
Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
if ('{self.app_id}' -in @('578080', '236390')) {{
    $antiCheat = & '{SCRIPTS}\Prepare-GameAntiCheat.ps1' -AppId {self.app_id}
    if ($antiCheat -cne 'GAME_ANTICHEAT_READY') {{
        throw 'The official game anti-cheat service did not start before launch.'
    }}
}}
[CustomerConsole]::Run($principal.SID.Value, $steam.FullName, '{arguments}', 0) | Out-Null
'{receipt}'
""")
            if result not in (receipt, "ALREADY_LAUNCHING"):
                raise RuntimeError("Unexpected Steam launch receipt")
            return result
        command = rf"""
$principal = Get-LocalUser -Name '{self.username}'
$registry = 'Registry::HKEY_USERS\' + $principal.SID.Value + '\Software\Valve\Steam\ActiveProcess'
$active = Get-ItemProperty -LiteralPath $registry -ErrorAction SilentlyContinue
if (!$active -or !$active.ActiveUser) {{ 'WAITING_FOR_STEAM'; return }}
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$console = Join-Path (Get-CustomerSteamRoot) 'logs\console_log.txt'
$action = Get-Content -LiteralPath $console -Tail 100 -ErrorAction SilentlyContinue |
    Where-Object {{ $_ -match 'GameAction \[AppID 3240220, ActionID \d+\]' }} | Select-Object -Last 1
if ($action -match '^\[(?<when>\d{{4}}-\d{{2}}-\d{{2}} \d{{2}}:\d{{2}}:\d{{2}})\].*LaunchApp waiting for user response to ShowEula') {{
    $when = [DateTime]::ParseExact($Matches.when,'yyyy-MM-dd HH:mm:ss',[Globalization.CultureInfo]::InvariantCulture)
    if ((Get-Date) - $when -lt [TimeSpan]::FromSeconds(30)) {{ 'ALREADY_LAUNCHING'; return }}
}}
$launching = @(Get-Process | Where-Object ProcessName -in @(
    'GTA5_Enhanced','GTA5_Enhanced_BE','PlayGTAV'
))
if ($launching | Where-Object {{
    $_.SessionId -ne 0 -and $_.Path -in @(
        'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe',
        'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced_BE.exe',
        'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\PlayGTAV.exe')
}}) {{ 'ALREADY_LAUNCHING'; return }}
$steam = Get-Item -LiteralPath (Join-Path (Get-CustomerSteamRoot) 'steam.exe')
if ($steam.Attributes -band [IO.FileAttributes]::ReparsePoint) {{ throw 'Unexpected Steam executable.' }}
$signature = Get-AuthenticodeSignature -LiteralPath $steam.FullName
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {{
    throw 'The installed Steam executable did not pass Valve signature verification.'
}}
Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
$arguments = '-applaunch 3240220'
[CustomerConsole]::Run($principal.SID.Value, $steam.FullName, $arguments, 0) | Out-Null
'GTA_LAUNCH_DISPATCHED'
"""
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            result = launch_receipt(send, command)
        if result not in ("WAITING_FOR_STEAM", "ALREADY_LAUNCHING", "GTA_LAUNCH_DISPATCHED"):
            raise RuntimeError("Unexpected post-authentication launch receipt")
        return result

    def launch_gta_executable(self):
        """Fallback to the verified executable after a silent Steam handoff failure."""
        if self.app_id != 3240220:
            raise ValueError("Direct executable launch is only valid for GTA Enhanced")
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            console = powershell(send, ["-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "RemoteSigned", "-Command", rf"""
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$log = Join-Path (Get-CustomerSteamRoot) 'logs\console_log.txt'
$action = Get-Content -LiteralPath $log -Tail 100 -ErrorAction SilentlyContinue |
    Where-Object {{ $_ -match 'GameAction \[AppID 3240220, ActionID \d+\]' }} |
    Select-Object -Last 1
if ($action -match 'LaunchApp waiting for user response to ShowEula') {{
    'WAITING_FOR_EULA'
}}
"""], timeout=20)
        if console == "WAITING_FOR_EULA":
            return console
        command = rf"""
$principal = Get-LocalUser -Name '{self.username}'
$active = Get-ItemProperty -LiteralPath (
    'Registry::HKEY_USERS\' + $principal.SID.Value + '\Software\Valve\Steam\ActiveProcess'
) -ErrorAction SilentlyContinue
if (!$active -or !$active.ActiveUser) {{ 'WAITING_FOR_STEAM'; return }}
$game = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
$signature = Get-AuthenticodeSignature -LiteralPath $game
if ($signature.Status -ne 'Valid' -or
    $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)="?(?:Rockstar Games|Take-Two)') {{
    throw 'The GTA executable did not pass Rockstar signature verification.'
}}
$pins = Get-Content -LiteralPath '{SCRIPTS}\capture-executables.json' -Raw | ConvertFrom-Json
if ($pins.GTA5_Enhanced.sha256 -ne (Get-FileHash -LiteralPath $game).Hash) {{
    throw 'The GTA executable does not match the approved capture manifest.'
}}
if (@(Get-Process -Name GTA5_Enhanced -ErrorAction SilentlyContinue | Where-Object {{
    $_.SessionId -ne 0 -and $_.Path -eq $game
}}).Count) {{ 'ALREADY_LAUNCHING'; return }}
Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
$id = [CustomerConsole]::Run($principal.SID.Value, $game, '', 0)
$process = Get-Process -Id $id -ErrorAction Stop
if ($process.SessionId -eq 0) {{ throw 'GTA did not start in the customer console.' }}
'GTA_EXECUTABLE_DISPATCHED'
"""
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            result = launch_receipt(send, command)
        if result not in ("WAITING_FOR_STEAM", "WAITING_FOR_EULA",
                          "ALREADY_LAUNCHING", "GTA_EXECUTABLE_DISPATCHED"):
            raise RuntimeError("Unexpected verified GTA launch receipt")
        return result

    def cs2_launch_diagnostics(self):
        """Report launch state without exporting Steam log lines or account data."""
        return self.invoke(rf"""
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$root = Get-CustomerSteamRoot
$library = 'G:\SteamLibrary'
$vdf = Join-Path $root 'steamapps\libraryfolders.vdf'
$registered = (Test-Path -LiteralPath $vdf) -and
    (Select-String -LiteralPath $vdf -Pattern 'G:\\SteamLibrary' -SimpleMatch -Quiet)
$manifest = Join-Path $library 'steamapps\appmanifest_730.acf'
$state = 'missing'
if (Test-Path -LiteralPath $manifest -PathType Leaf) {{
    $match = [regex]::Match([IO.File]::ReadAllText($manifest), '"StateFlags"\s+"([0-9]{{1,9}})"')
    $state = if ($match.Success) {{ $match.Groups[1].Value }} else {{ 'invalid' }}
}}
$count = @(Get-CimInstance Win32_Process -Filter "Name='cs2.exe'").Count
$steamEvents = @(foreach ($name in @('console_log.txt','content_log.txt','gameprocess_log.txt')) {{
    $path = Join-Path (Join-Path $root 'logs') $name
    if (Test-Path -LiteralPath $path -PathType Leaf) {{
        Get-Content -LiteralPath $path -Tail 160 |
            Where-Object {{ $_ -match '(?i)(?:AppID|AppId=|App)\s*730\b' }}
    }}
}})
$flags = @(if ($steamEvents -match 'disk write|read.only|access.denied|not writable') {{ 'storage' }}
           if ($steamEvents -match 'update required|update queued|downloading|verifying|reconfiguring') {{ 'update' }}
           if ($steamEvents -match 'no licenses|missing license|not owned') {{ 'license' }}
           if ($steamEvents -match 'launch failed|failed to start|failed to launch') {{ 'launch-failed' }}
           if ($steamEvents -match 'waiting for user response|ShowEula') {{ 'dialog' }}
           if ($steamEvents -match 'adding process|process added|running application') {{ 'process-started' }})
$connection = 'unknown'
$connectionLog = Join-Path (Join-Path $root 'logs') 'connection_log.txt'
if (Test-Path -LiteralPath $connectionLog -PathType Leaf) {{
    $transition = Get-Content -LiteralPath $connectionLog -Tail 160 |
        Where-Object {{ $_ -match 'Session Replaced|ConnectionDisconnected|LogOnCompleted' }} |
        Select-Object -Last 1
    if ($transition -match 'Session Replaced') {{ $connection = 'replaced' }}
    elseif ($transition -match 'ConnectionDisconnected') {{ $connection = 'disconnected' }}
    elseif ($transition -match 'LogOnCompleted') {{ $connection = 'logon-completed' }}
}}
"registered=$registered steam_state=$state cs2_processes=$count steam_events=$($steamEvents.Count) flags=$($flags -join ',') steam_connection=$connection"
""")

    def mount_library(self, game_build, *, executable_sha256=None, stop_steam_only=False):
        if not re.fullmatch(r"[0-9]{1,15}", game_build):
            raise ValueError("Expected the configured Enhanced build")
        if self.app_id == 730:
            if not isinstance(executable_sha256, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", executable_sha256):
                raise ValueError("Expected the pinned CS2 executable digest")
            self._ensure_script_bundle((
                "Test-CS2Library.ps1", "Prepare-CS2Library.ps1",
                "Prepare-SteamCommonRedist.ps1",
                "Get-CustomerSteamRoot.ps1", "cs2-27045800.acf",
                "gamestate_integration_cloudgaming.cfg"))
            self._ensure_redistributables()
            seat = "" if self.runtime.game_readonly else f" -OverlaySeat '{self.username}'"
            action = " -StopSteamOnly" if stop_steam_only else ""
            result = self.invoke(
                f"& '{SCRIPTS / 'Prepare-CS2Library.ps1'}' -Build '{game_build}' -ExecutableSha256 '{executable_sha256}'{seat}{action}",
                command_timeout=100,
            )
            if re.fullmatch(r"CS2_LIBRARY_ERROR stage=[a-z-]+ type=[A-Za-z0-9]+", result):
                raise RuntimeError(result)
            expected = "CS2_STEAM_STOPPED" if stop_steam_only else "CS2_LIBRARY_READY"
            if result != expected:
                raise RuntimeError(
                    f"CS2 library preparation returned {result or 'no receipt'}")
            return True
        seed = ""
        if game_build == "25971420":
            asset = Path(__file__).with_name("guest") / "windows" / f"gta-enhanced-{game_build}.acf"
            manifest = asset.read_bytes()
            if sha256(manifest).hexdigest() != "4f2e915083461b714084783606a745ac3d521ae6098a0abf8076ebbcfa8abce7":
                raise RuntimeError("The sealed Enhanced manifest did not match its provenance")
            seed = b64encode(manifest).decode("ascii")
        result = self.invoke(rf'''
try {{
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$steam = Get-CustomerSteamRoot
$steamExe = Join-Path $steam 'steam.exe'
$steamSignature = Get-AuthenticodeSignature -LiteralPath $steamExe
if ($steamSignature.Status -ne 'Valid' -or $steamSignature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {{
    throw 'The installed Steam executable did not pass Valve signature verification.'
}}
$principal = Get-LocalUser -Name '{self.username}'
$runKey = [Microsoft.Win32.Registry]::Users.OpenSubKey(
    ($principal.SID.Value + '\Software\Microsoft\Windows\CurrentVersion\Run'), $true)
if ($runKey) {{
    try {{
        $autoStart = $runKey.GetValue('Steam')
        if ($autoStart -and $autoStart -match ('^"?'+[regex]::Escape($steamExe)+'"?(?:\s|$)')) {{
            $runKey.DeleteValue('Steam', $false)
        }}
    }} finally {{ $runKey.Dispose() }}
}}
if (Get-Process -Name steam -ErrorAction SilentlyContinue) {{
    Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
    [CustomerConsole]::Run($principal.SID.Value, $steamExe, '-shutdown', 0) | Out-Null
    for ($attempt=0; $attempt -lt 15 -and (Get-Process -Name steam -ErrorAction SilentlyContinue); ++$attempt) {{
        Start-Sleep -Seconds 1
    }}
    if (Get-Process -Name steam -ErrorAction SilentlyContinue) {{ throw 'Steam must be stopped during library setup.' }}
}}
$disk = $null
for ($attempt=0; $attempt -lt 40; ++$attempt) {{
    $disks = @(Get-Disk | Where-Object {{
        $_.SerialNumber -and (
            $_.SerialNumber.Trim() -ceq 'pcg-games' -or
            ($_.BusType -eq 'NVMe' -and $_.SerialNumber.Trim().StartsWith('pcg-games')))
    }})
    if ($disks.Count -gt 1) {{ throw 'Ambiguous warm game disk.' }}
    if ($disks.Count -eq 1) {{ $disk = $disks[0]; break }}
    Start-Sleep -Milliseconds 250
}}
if (!$disk) {{
    $observed = @(Get-Disk | ForEach-Object {{
        "$($_.Number):$($_.BusType):$($_.OperationalStatus):offline=$($_.IsOffline):serial=$($_.SerialNumber)"
    }}) -join '; '
    throw "Warm game disk was not enumerated. Observed disks: $observed"
}}
if ($disk.IsBoot -or $disk.IsSystem) {{
    throw 'The warm game disk matched a protected Windows disk.'
}}
if ($disk.IsOffline) {{
    # Windows persists the offline attribute for a disk with the same unique
    # identity. detach() deliberately clears drive access by taking a writable
    # overlay offline before removal, so the next lease must bring it online.
    Set-Disk -Number $disk.Number -IsOffline $false -ErrorAction Stop
    for ($attempt=0; $attempt -lt 20; ++$attempt) {{
        $disk = Get-Disk -Number $disk.Number
        if (!$disk.IsOffline -and $disk.OperationalStatus -eq 'Online') {{ break }}
        Start-Sleep -Milliseconds 250
    }}
    if (!$disk -or $disk.IsOffline -or $disk.OperationalStatus -ne 'Online') {{
        throw 'The warm game disk did not come online.'
    }}
    Update-HostStorageCache -ErrorAction Stop
}}
$library = @()
$partition = @()
for ($attempt=0; $attempt -lt 40; ++$attempt) {{
    $partition = @(Get-Partition -DiskNumber $disk.Number -ErrorAction SilentlyContinue |
        Sort-Object Size -Descending | Select-Object -First 1)
    if ($partition.Count -eq 1) {{
        # The library label is descriptive, not an identity boundary. The
        # approved QCOW2 is bound to the unique QEMU serial above and its
        # contents are verified by manifest, signature and executable hash.
        $library = @(Get-Volume -Partition $partition[0] -ErrorAction SilentlyContinue |
            Where-Object FileSystem -eq NTFS)
    }}
    if ($library.Count -gt 1) {{ throw 'Ambiguous Windows game volume.' }}
    if ($library.Count -eq 1) {{ break }}
    Start-Sleep -Milliseconds 250
}}
if ($library.Count -ne 1) {{
    $volumes = @(Get-Volume | ForEach-Object {{
        "$($_.DriveLetter):$($_.FileSystemLabel):$($_.FileSystem):$($_.HealthStatus)"
    }}) -join '; '
    $partitions = @(Get-Partition -DiskNumber $disk.Number -ErrorAction SilentlyContinue |
        ForEach-Object {{ "$($_.PartitionNumber):$($_.DriveLetter):$($_.Type):$($_.Size)" }}) -join '; '
    throw "Missing Windows game volume. Disks: $($disk.Number):$($disk.BusType):$($disk.OperationalStatus). Partitions: $partitions. Volumes: $volumes"
}}
if (!$library[0].DriveLetter) {{
    if ($partition.Count -ne 1) {{ throw 'The Windows game disk has no usable partition.' }}
    if (Get-Volume -DriveLetter G -ErrorAction SilentlyContinue) {{ throw 'The game drive letter is already occupied.' }}
    Set-Partition -InputObject $partition[0] -NewDriveLetter G
    Update-HostStorageCache
    for ($attempt=0; $attempt -lt 20; ++$attempt) {{
        $partition = @(Get-Partition -DiskNumber $disk.Number -ErrorAction SilentlyContinue |
            Sort-Object Size -Descending | Select-Object -First 1)
        $library = @(Get-Volume -Partition $partition[0] -ErrorAction SilentlyContinue |
            Where-Object FileSystem -eq NTFS)
        if ($library.Count -eq 1 -and $library[0].DriveLetter) {{ break }}
        Start-Sleep -Milliseconds 250
    }}
}}
if ($library.Count -ne 1 -or !$library[0].DriveLetter) {{
    throw 'The Windows game volume did not receive a drive letter.'
}}
$partition = Get-Partition -DriveLetter $library[0].DriveLetter
$disk = Get-Disk -Number $partition.DiskNumber
$nvme = $disk.BusType -eq 'NVMe' -and $disk.Model -eq 'QEMU NVMe Ctrl' -and
    $disk.SerialNumber -cmatch '^pcg-games {{11}}_00000001\.$'
$sata = $disk.BusType -eq 'SATA' -and $disk.SerialNumber.Trim() -eq 'pcg-games'
$usb = $disk.BusType -eq 'USB' -and $disk.IsReadOnly -and
    $disk.Model.Trim() -eq 'QEMU HARDDISK' -and $disk.SerialNumber.Trim() -eq 'pcg-games'
if ($partition.IsBoot -or $partition.IsSystem -or !($nvme -or $sata -or $usb)) {{
    throw 'The game volume does not belong to the leased library disk.'
}}
if ($library[0].DriveLetter -ne 'G') {{
    if (Get-Volume -DriveLetter G -ErrorAction SilentlyContinue) {{ throw 'The game drive letter is already occupied.' }}
    Set-Partition -InputObject $partition -NewDriveLetter G
}}
$manifest = 'G:\SteamLibrary\steamapps\appmanifest_3240220.acf'
$game = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
for ($attempt=0; $attempt -lt 30; ++$attempt) {{
    if ([IO.File]::Exists($game)) {{ break }}
    Start-Sleep -Seconds 1
}}
if (![IO.File]::Exists($game) -and !$disk.IsReadOnly) {{
    try {{
        $check = [IO.File]::OpenRead($game)
        $check.Dispose()
    }} catch {{
        $failure = $_.Exception.GetBaseException()
        if (($failure.HResult -band 65535) -eq 1392) {{
            # Repair only the disposable game overlay after Windows reports
            # filesystem corruption on the verified library disk.
            $repair = Start-Process -FilePath "$env:SystemRoot\System32\chkdsk.exe" -ArgumentList 'G:', '/x', '/f' -PassThru -WindowStyle Hidden
            if (!$repair.WaitForExit(45000)) {{
                Stop-Process -InputObject $repair -Force
                throw 'The Windows game-volume repair timed out.'
            }}
        }}
    }}
}}
if (![IO.File]::Exists($game)) {{
    $currentPartition = Get-Partition -DriveLetter G -ErrorAction SilentlyContinue
    $volume = Get-Volume -DriveLetter G -ErrorAction SilentlyContinue
    $locations = @('G:\SteamLibrary','G:\SteamLibrary\steamapps',
        'G:\SteamLibrary\steamapps\common',
        'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced')
    $counts = foreach ($location in $locations) {{
        if ([IO.Directory]::Exists($location)) {{
            [IO.Directory]::GetFileSystemEntries($location).Length
        }} else {{ 'missing' }}
    }}
    $direct = $volume.Path + $game.Substring(3)
    try {{
        $check = [IO.File]::OpenRead($game)
        $check.Dispose()
        $failure = 'read succeeded after retry'
    }} catch {{ $failure = $_.Exception.GetBaseException().Message }}
    throw "Enhanced executable not visible on disk $($currentPartition.DiskNumber), directory counts $($counts -join ','), volume path visible $([IO.File]::Exists($direct)). $failure"
}}
$existingManifest = Get-Item -LiteralPath $manifest -ErrorAction SilentlyContinue
if ($existingManifest -and ($existingManifest.PSIsContainer -or
    ($existingManifest.Attributes -band [IO.FileAttributes]::ReparsePoint))) {{
    throw 'The Enhanced library manifest path is invalid.'
}}
$signature = Get-AuthenticodeSignature -LiteralPath $game
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)="?(?:Rockstar Games|Take-Two)') {{
    throw 'The approved library does not contain a signed Rockstar executable.'
}}
$gameHash = (Get-FileHash -LiteralPath $game).Hash
$content = if ($existingManifest) {{ [IO.File]::ReadAllText($manifest) }} else {{ '' }}
$id = [regex]::Match($content, '"appid"\s+"([0-9]+)"').Groups[1].Value
$build = [regex]::Match($content, '"buildid"\s+"([0-9]+)"').Groups[1].Value
$approvedManifest = '{seed}'
if (!$disk.IsReadOnly -and $id -eq '3240220' -and $approvedManifest -and
    $gameHash -eq 'b48e80f5fc899eb89e5dcc9f3b68e9551cc8dcfac78b2a940b207e569e9987ea') {{
    # Re-seed the sealed manifest in the disposable game overlay. This keeps
    # the qualified Rockstar SDK (101103150) while marking the 1899671 depot
    # at the current manifest so Steam does not schedule the broken SDK
    # refresh. A reported different build always fails validation below.
    $replacement = $manifest + '.pcg-' + [Guid]::NewGuid().ToString('N')
    try {{
        [IO.File]::WriteAllBytes($replacement, [Convert]::FromBase64String($approvedManifest))
        if ($existingManifest) {{
            [IO.File]::Replace($replacement, $manifest, [NullString]::Value)
        }} else {{
            [IO.File]::Move($replacement, $manifest)
        }}
    }} finally {{
        if ([IO.File]::Exists($replacement)) {{ [IO.File]::Delete($replacement) }}
    }}
    $content = [IO.File]::ReadAllText($manifest)
    $id = [regex]::Match($content, '"appid"\s+"([0-9]+)"').Groups[1].Value
    $build = [regex]::Match($content, '"buildid"\s+"([0-9]+)"').Groups[1].Value
}}
if ($id -ne '3240220' -or $build -ne '{game_build}') {{
    throw "The Enhanced manifest does not match approved build {game_build}. Observed build: '$build'."
}}
$pins = Join-Path '{SCRIPTS}' 'capture-executables.json'
$current = if (Test-Path -LiteralPath $pins -PathType Leaf) {{
    Get-Content -LiteralPath $pins -Raw | ConvertFrom-Json
}} else {{
    [pscustomobject]@{{}}
}}
$current | Add-Member -NotePropertyName steam -NotePropertyValue @{{sha256=(Get-FileHash -LiteralPath $steamExe).Hash}} -Force
$webhelper = Join-Path $steam 'bin\cef\cef.win64\steamwebhelper.exe'
if (Test-Path -LiteralPath $webhelper -PathType Leaf) {{
    $current | Add-Member -NotePropertyName steamwebhelper -NotePropertyValue @{{
        sha256=(Get-FileHash -LiteralPath $webhelper).Hash
        titles=@('Sign in to Steam','Steam Sign In','Steam Login','Steam Guard')
    }} -Force
}}
$current | Add-Member -NotePropertyName GTA5_Enhanced -NotePropertyValue @{{sha256=$gameHash}} -Force
$pending = $pins + '.new'
[IO.File]::WriteAllText($pending, ($current | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))
if (Test-Path -LiteralPath $pins -PathType Leaf) {{
    [IO.File]::Replace($pending, $pins, [NullString]::Value)
}} else {{
    [IO.File]::Move($pending, $pins)
}}
$steamApps = Join-Path $steam 'steamapps'
$null = [IO.Directory]::CreateDirectory($steamApps)
$primary = $steam.Replace('\','\\')
$folders = @"
"libraryfolders"
{{
    "0"
    {{
        "path" "$primary"
        "apps" {{}}
    }}
    "1"
    {{
        "path" "G:\\SteamLibrary"
        "apps"
        {{
            "3240220" "0"
        }}
    }}
}}
"@
[IO.File]::WriteAllText((Join-Path $steamApps 'libraryfolders.vdf'), $folders, [Text.UTF8Encoding]::new($false))
'WINDOWS_LIBRARY_READY'
}} catch {{
    'WINDOWS_LIBRARY_ERROR: ' + $_.Exception.Message
}}
''', command_timeout=130)
        if result.startswith("WINDOWS_LIBRARY_ERROR: "):
            raise RuntimeError(result)
        return result == "WINDOWS_LIBRARY_READY"

    def mount_standard_library(self, game_build, executable_sha256):
        """Mount and verify one non-Vault Steam catalog image."""
        if self.app_id == 3240220:
            raise ValueError("Enhanced has a dedicated Vault-aware library path")
        if (not isinstance(game_build, str) or not game_build.isdecimal()
                or not 1 <= len(game_build) <= 15):
            raise ValueError("Expected the configured game build")
        if (not isinstance(executable_sha256, str)
                or not re.fullmatch(r"[a-fA-F0-9]{64}", executable_sha256)):
            raise ValueError("Expected the configured executable digest")
        spec = self.game
        self._ensure_script_bundle((
            "Get-CustomerSteamRoot.ps1", "Prepare-GameAntiCheat.ps1",
            "Prepare-GameFirewall.ps1",
            "Prepare-SteamCommonRedist.ps1"))
        self._ensure_redistributables()
        result = self.invoke(rf'''
try {{
$ErrorActionPreference = 'Stop'
$mountClock = [Diagnostics.Stopwatch]::StartNew()
$mountMarks = [ordered]@{{}}
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$steam = Get-CustomerSteamRoot
$steamExe = Join-Path $steam 'steam.exe'
$steamSignature = Get-AuthenticodeSignature -LiteralPath $steamExe
if ($steamSignature.Status -ne 'Valid' -or
        $steamSignature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {{
    throw 'Steam executable signature verification failed.'
}}
$principal = Get-LocalUser -Name '{self.username}'
$runKey = [Microsoft.Win32.Registry]::Users.OpenSubKey(
    ($principal.SID.Value + '\Software\Microsoft\Windows\CurrentVersion\Run'), $true)
if ($runKey) {{
    try {{
        $autoStart = $runKey.GetValue('Steam')
        if ($autoStart -and $autoStart -match ('^"?'+[regex]::Escape($steamExe)+'"?(?:\s|$)')) {{
            $runKey.DeleteValue('Steam', $false)
        }}
    }} finally {{ $runKey.Dispose() }}
}}
if (Get-Process -Name steam -ErrorAction SilentlyContinue) {{
    Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
    [CustomerConsole]::Run($principal.SID.Value, $steamExe, '-shutdown', 0) | Out-Null
    for ($attempt=0; $attempt -lt 15 -and (Get-Process -Name steam -ErrorAction SilentlyContinue); ++$attempt) {{
        Start-Sleep -Seconds 1
    }}
    if (Get-Process -Name steam -ErrorAction SilentlyContinue) {{
        throw 'Steam must stop before the catalog library is mounted.'
    }}
}}
$mountMarks['steam-stop'] = $mountClock.Elapsed.TotalSeconds
$disk = $null
for ($attempt=0; $attempt -lt 15; ++$attempt) {{
    $disks = @(Get-Disk | Where-Object {{
        $_.SerialNumber -and (
            $_.SerialNumber.Trim() -eq 'pcg-games' -or
            ($_.BusType -eq 'NVMe' -and $_.SerialNumber.Trim().StartsWith('pcg-games')))
    }})
    if ($disks.Count -eq 1) {{ $disk = $disks[0]; break }}
    Start-Sleep -Seconds 1
}}
if (!$disk -or $disk.IsBoot -or $disk.IsSystem) {{
    throw 'Missing or ambiguous catalog game disk.'
}}
if ($disk.IsOffline) {{
    Set-Disk -Number $disk.Number -IsOffline $false -ErrorAction Stop
    for ($attempt=0; $attempt -lt 30; ++$attempt) {{
        $disk = Get-Disk -Number $disk.Number
        if (!$disk.IsOffline -and $disk.OperationalStatus -eq 'Online') {{ break }}
        Start-Sleep -Milliseconds 500
    }}
    if (!$disk -or $disk.IsOffline -or $disk.OperationalStatus -ne 'Online') {{
        throw 'The catalog game disk did not come online.'
    }}
}}
$partition = @(Get-Partition -DiskNumber $disk.Number | Sort-Object Size -Descending | Select-Object -First 1)
if ($partition.Count -ne 1) {{ throw 'The catalog game disk has no usable partition.' }}
$driveReady = $partition[0].DriveLetter -eq 'G'
$lastDriveError = $null
for ($attempt=0; $attempt -lt 20 -and !$driveReady; ++$attempt) {{
    if (Get-Volume -DriveLetter G -ErrorAction SilentlyContinue) {{
        throw 'The game drive letter is occupied.'
    }}
    try {{
        Update-HostStorageCache -ErrorAction Stop
        $partition = @(Get-Partition -DiskNumber $disk.Number | Sort-Object Size -Descending | Select-Object -First 1)
        if ($partition.Count -ne 1) {{ throw 'The catalog game disk has no usable partition.' }}
        Set-Partition -InputObject $partition[0] -NewDriveLetter G -ErrorAction Stop
        Start-Sleep -Seconds 1
        $partition = @(Get-Partition -DiskNumber $disk.Number | Sort-Object Size -Descending | Select-Object -First 1)
        $driveReady = $partition.Count -eq 1 -and $partition[0].DriveLetter -eq 'G'
    }} catch {{
        $lastDriveError = $_
        if ($attempt -lt 19) {{ Start-Sleep -Seconds 1 }}
    }}
}}
if (!$driveReady) {{
    if ($lastDriveError) {{ throw $lastDriveError }}
    throw 'The catalog game drive could not be assigned letter G.'
}}
$mountMarks['drive-ready'] = $mountClock.Elapsed.TotalSeconds
$manifest = 'G:\SteamLibrary\steamapps\{spec.manifest_name}'
$game = '{spec.executable_path}'
for ($attempt=0; $attempt -lt 30; ++$attempt) {{
    if ([IO.File]::Exists($game) -and [IO.File]::Exists($manifest)) {{ break }}
    Start-Sleep -Seconds 1
}}
if (![IO.File]::Exists($game) -or ![IO.File]::Exists($manifest)) {{
    throw 'The verified catalog game files are not visible.'
}}
$mountMarks['files-visible'] = $mountClock.Elapsed.TotalSeconds
$content = [IO.File]::ReadAllText($manifest)
$id = [regex]::Match($content, '"appid"\s+"([0-9]+)"').Groups[1].Value
$build = [regex]::Match($content, '"buildid"\s+"([0-9]+)"').Groups[1].Value
$installDir = [regex]::Match($content, '"installdir"\s+"([^"]+)"').Groups[1].Value
$state = [regex]::Match($content, '"StateFlags"\s+"([0-9]+)"').Groups[1].Value
if ($id -ne '{self.app_id}' -or $build -ne '{game_build}' -or
        $installDir -cne '{spec.install_dir}' -or $state -ne '4') {{
    throw "Catalog manifest mismatch for AppID {self.app_id}."
}}
$gameHash = (Get-FileHash -LiteralPath $game -Algorithm SHA256).Hash
if ($gameHash -ne '{executable_sha256.upper()}') {{
    throw 'Catalog executable does not match the approved digest.'
}}
$mountMarks['executable-hash'] = $mountClock.Elapsed.TotalSeconds
$prerequisites = & '{SCRIPTS}\Prepare-SteamCommonRedist.ps1' -SteamRoot $steam
if ($prerequisites -cne 'STEAM_COMMON_REDIST_READY') {{
    throw 'Steam common redistributables did not provision cleanly.'
}}
$mountMarks['prerequisites'] = $mountClock.Elapsed.TotalSeconds
if ('{self.app_id}' -in @('578080', '236390')) {{
    $antiCheat = & '{SCRIPTS}\Prepare-GameAntiCheat.ps1' -AppId {self.app_id}
    if ($antiCheat -cne 'GAME_ANTICHEAT_READY') {{
        throw 'The official game anti-cheat service did not provision cleanly.'
    }}
}}
$mountMarks['anti-cheat'] = $mountClock.Elapsed.TotalSeconds
$firewall = & '{SCRIPTS}\Prepare-GameFirewall.ps1' -AppId {self.app_id}
if ($firewall -cne 'GAME_FIREWALL_READY') {{
    throw 'The official game firewall rules did not provision cleanly.'
}}
$mountMarks['firewall'] = $mountClock.Elapsed.TotalSeconds
$pins = Join-Path '{SCRIPTS}' 'capture-executables.json'
$current = if (Test-Path -LiteralPath $pins) {{
    Get-Content -LiteralPath $pins -Raw | ConvertFrom-Json
}} else {{ [pscustomobject]@{{}} }}
$current | Add-Member -NotePropertyName steam -NotePropertyValue @{{
    sha256=(Get-FileHash -LiteralPath $steamExe).Hash
    titles=@('Sign in to Steam','Steam Sign In','Steam Login','Steam Guard')
}} -Force
$webhelper = Join-Path $steam 'bin\cef\cef.win64\steamwebhelper.exe'
if (Test-Path -LiteralPath $webhelper -PathType Leaf) {{
    $current | Add-Member -NotePropertyName steamwebhelper -NotePropertyValue @{{
        sha256=(Get-FileHash -LiteralPath $webhelper).Hash
        titles=@('Sign in to Steam','Steam Sign In','Steam Login','Steam Guard')
    }} -Force
}}
$current | Add-Member -NotePropertyName '{spec.process_name}' -NotePropertyValue @{{
    sha256=$gameHash
    titles=if ({self.app_id} -eq 2357570) {{
        @('Overwatch','Overwatch 2','Battle.net','Blizzard Login')
    }} elseif ({self.app_id} -eq 230410) {{
        @('Warframe','Warframe Login')
    }} else {{
        @('{spec.title}')
    }}
}} -Force
if ({self.app_id} -eq 2357570) {{
    $browser = 'G:\SteamLibrary\steamapps\common\Overwatch\BlizzardBrowser\BlizzardBrowser.exe'
    $browserSignature = Get-AuthenticodeSignature -LiteralPath $browser
    if (!(Test-Path -LiteralPath $browser -PathType Leaf) -or
            $browserSignature.Status -ne 'Valid' -or
            $browserSignature.SignerCertificate.Subject -notmatch
            '(?:^|,\s*)(?:CN|O)="?(?:Blizzard Entertainment|Blizzard)') {{
        throw 'The Overwatch official browser did not pass publisher validation.'
    }}
    $current | Add-Member -NotePropertyName BlizzardBrowser -NotePropertyValue @{{
        sha256=(Get-FileHash -LiteralPath $browser -Algorithm SHA256).Hash
        titles=@('Overwatch','Overwatch 2','Battle.net','Blizzard Login')
    }} -Force
}}
if ({self.app_id} -eq 230410) {{
    $launcher = 'G:\SteamLibrary\steamapps\common\Warframe\Tools\Launcher.exe'
    $launcherSignature = Get-AuthenticodeSignature -LiteralPath $launcher
    if (!(Test-Path -LiteralPath $launcher -PathType Leaf) -or
            $launcherSignature.Status -ne 'Valid' -or
            $launcherSignature.SignerCertificate.Subject -notmatch
            '(?:^|,\s*)(?:CN|O)="?Digital Extremes') {{
        throw 'The Warframe launcher did not pass publisher validation.'
    }}
    $current | Add-Member -NotePropertyName Launcher -NotePropertyValue @{{
        sha256=(Get-FileHash -LiteralPath $launcher -Algorithm SHA256).Hash
        titles=@('Warframe')
    }} -Force
}}
$pending = $pins + '.catalog-new'
[IO.File]::WriteAllText($pending, ($current | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))
if (Test-Path -LiteralPath $pins -PathType Leaf) {{
    [IO.File]::Replace($pending, $pins, [NullString]::Value)
}} else {{
    [IO.File]::Move($pending, $pins)
}}
$mountMarks['capture-pins'] = $mountClock.Elapsed.TotalSeconds
$steamApps = Join-Path $steam 'steamapps'
$null = [IO.Directory]::CreateDirectory($steamApps)
$primary = $steam.Replace('\','\\')
$folders = @"
"libraryfolders"
{{
    "0"
    {{
        "path" "$primary"
        "apps" {{}}
    }}
    "1"
    {{
        "path" "G:\\SteamLibrary"
        "apps"
        {{
            "{self.app_id}" "0"
        }}
    }}
}}
"@
[IO.File]::WriteAllText((Join-Path $steamApps 'libraryfolders.vdf'), $folders, [Text.UTF8Encoding]::new($false))
$mountMarks['steam-library'] = $mountClock.Elapsed.TotalSeconds
Add-Content -LiteralPath (Join-Path $env:ProgramData 'CloudGamingV2\mount-timing.log') `
    -Value (($mountMarks | ConvertTo-Json -Compress)) -ErrorAction SilentlyContinue
'CATALOG_LIBRARY_READY'
}} catch {{
    'CATALOG_LIBRARY_ERROR: ' + $_.Exception.Message +
        ' | ' + ($_.InvocationInfo.PositionMessage -replace "`r?`n", ' ') +
        ' | ' + $_.FullyQualifiedErrorId
}}
''', command_timeout=360)
        if result.startswith("CATALOG_LIBRARY_ERROR: "):
            raise RuntimeError(result)
        return result == "CATALOG_LIBRARY_READY"

    def start(self, phase, endpoint, audio=False, sender_turn=None):
        if phase not in ("game", "auth") or not re.fullmatch(
                r"http://10\.0\.2\.2:18751/[A-Za-z0-9_-]{32}/whip", endpoint):
            raise ValueError("Unexpected customer media generation")
        track = "-PilotDirectAudio" if audio and phase == "game" else "-PilotVideoOnly"
        media = (cs2_media_profile() if self.app_id == 730 and phase == "game"
                 else {**gta_media_profile(), "PCG_CS2_SEPARATE_AUDIO_SYNC": 0})
        duration = 14700 if phase == "game" else 750
        synthetic_dxgi = os.environ.get("PCG_QA_SYNTHETIC_DXGI") == "1" and self.app_id == 3240220
        args = (f'-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "{SCRIPTS}\\Test-QAWebRtc.ps1" '
                f'-Endpoint {endpoint} -GtaEnhanced -CustomerPhase {phase} -CustomerAppId {self.app_id} -PilotGameOnly '
                f'-PilotDirectSender -PilotDataChannel -PilotLowDelay -PilotTrace -PilotStun '
                f'{"-SyntheticDxgi " if synthetic_dxgi else ""}{track} '
                f'-PilotVideoKbps {media["PCG_CS2_VIDEO_KBPS"]} '
                f'-PilotFecPercent {media["PCG_CS2_VIDEO_FEC_PERCENT"]} '
                f'-PilotAudioKbps {media["PCG_CS2_AUDIO_KBPS"]} '
                f'-PilotAudioFrameMs {media["PCG_CS2_AUDIO_FRAME_MS"]} '
                f'-PilotPlayoutMaxMs {media["PCG_CS2_PLAYOUT_MAX_MS"]} '
                f'{"-PilotSeparateAudioSync " if media["PCG_CS2_SEPARATE_AUDIO_SYNC"] else ""}'
                f'-PilotWidth {media["PCG_CS2_WIDTH"]} '
                f'-PilotHeight {media["PCG_CS2_HEIGHT"]} -DurationSeconds {duration}')
        if media["PCG_CS2_WIDTH"] == 2560 and media["PCG_CS2_HEIGHT"] == 1440:
            # The virtual display is driven by the IDD, while WGC resolves the
            # actual rendering adapter from the captured window. Keeping -1
            # here avoids selecting an unrelated physical NVIDIA connector.
            args += " -UseWindowAdapter"
        if self.ice_port_range:
            args += f' -IceMinPort {self.ice_port_range[0]} -IceMaxPort {self.ice_port_range[1]}'
            self.ensure_webrtc_firewall(self.ice_port_range)
        if sender_turn is not None:
            if (not isinstance(sender_turn, str)
                    or not re.fullmatch(r"turn://[^'\"\s]+@[0-9a-fA-F.:\[\]]+:[0-9]{1,5}", sender_turn)):
                raise ValueError("Invalid sender TURN route")
            # The reviewed TURN grammar excludes whitespace, so it can pass as
            # one native argument without quotes. Single quotes are not native
            # Windows shell quoting and break PowerShell -File binding.
            args += f" -PilotTurnUrl {sender_turn}"
        command = f"""
$principal = Get-LocalUser -Name '{self.username}'
if (!$principal.Enabled -or $principal.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {{
    throw 'Expected the limited customer seat.'
}}
Add-Type -Path '{SCRIPTS}\\CustomerConsole.cs'
$id = [CustomerConsole]::Run($principal.SID.Value, '{POWERSHELL}', '{args}', 0)
$media = Get-Process -Id $id -ErrorAction Stop
[string]$id + ':' + $media.StartTime.ToFileTimeUtc()
"""
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            result = launch_receipt(
                send, command,
                defer_read=self.app_id != 3240220,
                capture_output=self.app_id != 3240220,
            )
        if self.app_id != 3240220:
            result = read_launch_receipt(lambda: ready_agent(self.runtime.sockets / "agent.sock", timeout=12), result)
        if not re.fullmatch(r"[0-9]{1,10}:[0-9]{1,20}", result):
            raise RuntimeError("Unverified Windows sender process identity")
        self.runtime.windows_sender_process = tuple(map(int, result.split(":")))
        return True

    def start_pattern(self, endpoint, *, width, height, duration=180,
                      ice_port_range=None, video_kbps=25000, fec_percent=10):
        """Start the isolated dynamic D3D11 pattern sender used by generic QA."""
        if (not re.fullmatch(r"http://10\.0\.2\.2:18751/[A-Za-z0-9_-]{32}/whip", endpoint)
                or (width, height) not in ((1920, 1080), (2560, 1440))
                or type(duration) is not int or not 90 <= duration <= 750
                or video_kbps not in (5000, 8000, 12000, 15000, 20000, 25000)
                or fec_percent not in (0, 10, 20)):
            raise ValueError("Invalid synthetic pattern media configuration")
        if ice_port_range is not None and (
                not isinstance(ice_port_range, tuple)
                or any(type(port) is not int or not 1024 <= port <= 65535
                       for port in ice_port_range)):
            raise ValueError("Invalid synthetic pattern ICE port range")
        if ice_port_range is not None:
            self.ensure_webrtc_firewall(ice_port_range)
        names = ("Show-QADirect3D.ps1", "Test-QAWebRtc.ps1",
                 "Test-QAGraphics.ps1", "Run-QAPilotInput.ps1",
                 "PilotGst.cs", "QAPilotSendInput.cs", "CustomerConsole.cs",
                 "QAPatternSwapchain.exe")
        self._ensure_script_bundle(names)
        arguments = (
            f'-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned '
            f'-File "{SCRIPTS}\\Show-QADirect3D.ps1" -Endpoint {endpoint} -Nvidia '
            f'-Width {width} -Height {height} -DurationSeconds {duration} '
            f'-VideoKbps {video_kbps} -FecPercent {fec_percent}'
        )
        if ice_port_range is not None:
            arguments += f" -IceMinPort {ice_port_range[0]} -IceMaxPort {ice_port_range[1]}"
        command = f"""
$principal = Get-LocalUser -Name '{self.username}'
if (!$principal.Enabled -or $principal.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {{
    throw 'Expected the limited customer seat.'
}}
Add-Type -Path '{SCRIPTS}\\CustomerConsole.cs'
$id = [CustomerConsole]::Run($principal.SID.Value, '{POWERSHELL}', '{arguments}', 0)
$media = Get-Process -Id $id -ErrorAction Stop
[string]$id + ':' + $media.StartTime.ToFileTimeUtc()
"""
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            result = launch_receipt(send, command)
        if not re.fullmatch(r"[0-9]{1,10}:[0-9]{1,20}", result):
            raise RuntimeError("Unverified synthetic sender process identity")
        self.runtime.windows_sender_process = tuple(map(int, result.split(":")))
        return True

    def start_developer(self, endpoint, *, width=1920, height=1080,
                        video_kbps=20000, fec_percent=10, audio_kbps=128,
                        audio_frame_ms=10, playout_max_ms=20, sender_turn=None):
        """Start full-desktop WGC/NVENC/WebRTC in the persistent admin session."""
        if (not self.developer or not re.fullmatch(
                r"http://10\.0\.2\.2:18751/[A-Za-z0-9_-]{32}/whip", endpoint)
                or (width, height) not in ((1920, 1080), (2560, 1440))
                or video_kbps not in DEVELOPER_VIDEO_KBPS
                or fec_percent not in (0, 10, 20)
                or audio_kbps not in CS2_AUDIO_KBPS
                or audio_frame_ms not in CS2_AUDIO_FRAME_MS
                or playout_max_ms not in CS2_PLAYOUT_MAX_MS):
            raise ValueError("Invalid Developer Full Access media configuration")
        self.install_developer_scripts()
        args = (
            f'-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned '
            f'-File "{SCRIPTS}\\Test-QAWebRtc.ps1" -Endpoint {endpoint} '
            f'-DeveloperDesktop -DeveloperCapture wgc -PilotDirectSender '
            f'-PilotDataChannel -PilotLowDelay -PilotTrace -PilotStun '
            f'-PilotDirectAudio -PilotGccFollow '
            f'-PilotVideoKbps {video_kbps} -PilotFecPercent {fec_percent} '
            f'-PilotAudioKbps {audio_kbps} -PilotAudioFrameMs {audio_frame_ms} '
            f'-PilotPlayoutMaxMs {playout_max_ms} '
            f'-PilotWidth {width} -PilotHeight {height} -DurationSeconds 14700'
        )
        if self.ice_port_range:
            args += f' -IceMinPort {self.ice_port_range[0]} -IceMaxPort {self.ice_port_range[1]}'
            self.ensure_webrtc_firewall(self.ice_port_range)
        if sender_turn is not None:
            if (not isinstance(sender_turn, str)
                    or not re.fullmatch(r"turn://[^'\"\s]+@[0-9a-fA-F.:\[\]]+:[0-9]{1,5}", sender_turn)):
                raise ValueError("Invalid developer TURN route")
            args += f" -PilotTurnUrl {sender_turn}"
        command = f"""
$principal = Get-LocalUser -Name '{self.username}'
$administrators = @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)
if (!$principal.Enabled -or $principal.SID -notin $administrators) {{
    throw 'Expected the dedicated Developer Full Access administrator.'
}}
Add-Type -Path '{SCRIPTS}\\CustomerConsole.cs'
$id = [CustomerConsole]::RunDeveloper($principal.SID.Value, '{POWERSHELL}', '{args}', 0)
$media = Get-Process -Id $id -ErrorAction Stop
[string]$id + ':' + $media.StartTime.ToFileTimeUtc()
"""
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            result = launch_receipt(send, command)
        if not re.fullmatch(r"[0-9]{1,10}:[0-9]{1,20}", result):
            raise RuntimeError("Unverified Windows developer sender identity")
        self.runtime.windows_sender_process = tuple(map(int, result.split(":")))
        return True

    def ensure_webrtc_firewall(self, port_range):
        """Allow the exact WebRTC UDP port without exposing a firewall prompt."""
        start, end = port_range
        local_port = str(start) if start == end else f"{start}-{end}"
        rule_suffix = local_port.replace("-", "_")
        command = rf"""
$program = '{POWERSHELL}'
foreach ($direction in @('Inbound','Outbound')) {{
    $name = 'CloudGaming WebRTC ' + $direction + ' UDP {rule_suffix}'
    if (!(Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue)) {{
        New-NetFirewallRule -DisplayName $name -Direction $direction `
            -Program $program -Protocol UDP -LocalPort '{local_port}' `
            -Action Allow -Profile Any | Out-Null
    }}
}}
'FIREWALL_READY'
"""
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            result = powershell(send, [
                "-NoProfile", "-NonInteractive", "-Command", command,
            ], timeout=45)
        if result != "FIREWALL_READY":
            raise RuntimeError("Could not preauthorize the WebRTC UDP port")

    def process_check(self, action, *, timeout=25, boot_timeout=20):
        process = getattr(self.runtime, "windows_sender_process", None)
        if process is None:
            return False
        pid, started = process
        image_identity = (Path(__file__).with_name("guest") / "windows" / "Get-QAGameImage.ps1").read_text()
        result = self.invoke(f"""
function Test-Sender {{
    param($Process)
    if (!$Process) {{ return $false }}
    try {{ return !$Process.HasExited -and $Process.StartTime.ToFileTimeUtc() -eq {started} }}
    catch [InvalidOperationException] {{ return $false }}
}}
$media = Get-Process -Id {pid} -ErrorAction SilentlyContinue
if (!(Test-Sender $media)) {{ 'ABSENT'; return }}
{image_identity}
$owner = [QAGameImage]::OwnerSid({pid})
$image = [QAGameImage]::Path({pid})
if (!(Test-Sender $media)) {{ 'ABSENT'; return }}
if ($owner -ne (Get-LocalUser -Name '{self.username}').SID.Value -or
    $image -ne '{POWERSHELL}') {{ 'OWNER_UNVERIFIED'; return }}
{action}
""", boot_timeout=boot_timeout, command_timeout=timeout)
        receipts = [
            line.strip()
            for line in result.splitlines()
            if line.strip() in ("ABSENT", "PRESENT", "OWNER_UNVERIFIED")
        ]
        receipt = receipts[-1] if receipts else ""
        if receipt not in ("ABSENT", "PRESENT"):
            detail = receipt or ("INVALID_RECEIPT: " + result[-400:])
            raise RuntimeError(f"Windows sender process verification failed: {detail}")
        return receipt == "PRESENT"

    def alive(self):
        return self.process_check("'PRESENT'")

    def stop(self):
        if getattr(self.runtime, "windows_sender_process", None) is None:
            return True
        for attempt in range(2):
            try:
                self.process_check("""
if (!$media.WaitForExit(2500)) {
    try { & taskkill.exe /F /T /PID $media.Id 2>$null | Out-Null }
    finally {
        if (!$media.WaitForExit(2500)) { throw 'The Windows sender process tree is still active.' }
    }
}
'ABSENT'
""", timeout=45, boot_timeout=30)
                break
            except (ConnectionError, OSError, TimeoutError) as error:
                if attempt:
                    raise RuntimeError(
                        "Windows sender cleanup transport remained unavailable"
                    ) from error
                LOG.warning("Windows sender cleanup agent was busy; retrying once")
                sleep(1)
            except RuntimeError as error:
                if "INVALID_RECEIPT:" not in str(error) or attempt:
                    raise
                LOG.warning("Windows sender cleanup returned an empty receipt; retrying once")
                sleep(1)
        self.runtime.windows_sender_process = None
        return True


def run_golden(sender, network: WindowsLeaseNetwork, call, generation, stopping, *, audio=False, setup=False,
               launch_game=None, sender_turn=None):
    """Run the sender for an already restored/booting catalog lease."""
    LOG.info("%s: sender TURN route %s", network.session,
             "configured" if sender_turn else "not configured")
    exchange = WindowsMediaExchange(
        call, generation, network.permit_media_endpoints,
        network.permit_media_addresses)
    phase = None
    verified_game = False
    started = monotonic()
    # GTA Enhanced performs a one-time Rockstar Launcher self-upgrade on first
    # run, which legitimately needs more than the standard catalog window.
    launch_window = 600 if sender.app_id == 3240220 else 240
    deadline = started + launch_window
    next_launch_check = None
    launch_attempts = 0
    cs2_silent_dispatch = False
    initial_launch_pending = not setup and launch_game is not None
    next_steam_check = started
    auth_windows_seen = set()
    observer_timed_out = False
    game_capture_retries = 0
    try:
        while not stopping():
            if phase == "lobby":
                if not exchange.request("poll").get("launch_requested"):
                    sleep(1)
                    continue
                waiting = exchange.request("select-phase", phase="game")
                exchange = WindowsMediaExchange(
                    call, waiting["generation"], network.permit_media_endpoints,
                    network.permit_media_addresses)
                launch_game()
                phase = None
                deadline = monotonic() + launch_window
                launch_attempts = 0
                cs2_silent_dispatch = False
                game_capture_retries = 0
                next_launch_check = None
            if setup and sender.steam_authenticated():
                sleep(5)
                return sender.steam_authenticated()
            if initial_launch_pending and monotonic() >= next_steam_check:
                if sender.steam_authenticated():
                    launch_game()
                    LOG.info("%s: Steam authentication verified, game launch dispatched",
                             network.session)
                    next_launch_check = monotonic() + 8
                    initial_launch_pending = False
                    deadline = monotonic() + launch_window
                next_steam_check = monotonic() + 2
            try:
                target = sender.observe()
            except TimeoutError:
                if observer_timed_out or monotonic() >= deadline:
                    raise
                observer_timed_out = True
                LOG.warning("%s: Windows window observation timed out, retrying once", network.session)
                continue
            observer_timed_out = False
            if setup and target == "game":
                raise RuntimeError("Unexpected game window during Steam setup")
            if target == "auth" and sender.auth_window not in auth_windows_seen:
                auth_windows_seen.add(sender.auth_window)
                # Warframe's publisher launcher first runs a silent content
                # preprocessor without a game window, then relaunches the
                # actual game. Its first-run update needs a bounded longer
                # handoff than the Steam-only dialogs.
                auth_grace = 600 if sender.app_id in (3240220, 230410, 2357570) else 180
                deadline = max(deadline, monotonic() + auth_grace)
            if target == "auth" and monotonic() >= deadline:
                raise TimeoutError("Official Windows authentication timed out")
            if not target:
                if (not setup and not initial_launch_pending and next_launch_check is not None
                        and monotonic() >= next_launch_check):
                    if launch_attempts < 2:
                        if sender.app_id == 730 and cs2_silent_dispatch:
                            result = sender.launch_authenticated_game(use_cs2_uri=True)
                        else:
                            result = sender.launch_authenticated_game()
                    else:
                        # GTA Enhanced must continue through Steam/Rockstar.
                        # The direct executable can display ERR_NO_LAUNCHER and
                        # bypass the official launcher state.
                        result = "WAITING_FOR_STEAM_LAUNCH"
                    if result in {"GTA_LAUNCH_DISPATCHED", "CS2_LAUNCH_DISPATCHED",
                                  "STEAM_LAUNCH_DISPATCHED", "ALREADY_LAUNCHING"}:
                        launch_attempts += 1
                        if result != "ALREADY_LAUNCHING":
                            deadline = max(deadline, monotonic() + 90)
                    elif result == "GTA_EXECUTABLE_DISPATCHED":
                        deadline = max(deadline, monotonic() + 90)
                    elif result == "WAITING_FOR_EULA":
                        launch_attempts = 0
                    next_launch_check = monotonic() + 8
                    LOG.info("%s: Windows game launch status %s", network.session, result)
                    if result == "CS2_LAUNCH_DISPATCHED":
                        try:
                            report = sender.cs2_launch_diagnostics()
                            LOG.info("%s: CS2 launch diagnostics %s", network.session, report)
                            cs2_silent_dispatch = " cs2_processes=0 steam_events=0 " in report
                        except (RuntimeError, TimeoutError, OSError):
                            LOG.warning("%s: CS2 launch diagnostics unavailable", network.session)
                    next_launch_check = monotonic() + 30
                if monotonic() >= deadline:
                    raise TimeoutError("No approved Windows authentication or game window appeared")
                sleep(0.5)
                continue
            next_exchange = exchange.request("select-phase", phase=target)
            exchange = WindowsMediaExchange(
                call, next_exchange["generation"], network.permit_media_endpoints,
                network.permit_media_addresses)
            phase = target
            capture_started = monotonic()
            LOG.info("%s: selected %s window after %.1fs, media generation %s",
                     network.session, phase, capture_started - started, exchange.generation)
            retry_requested = False
            with network.signal(exchange) as broker:
                sender_started = monotonic()
                if not sender.start(phase, broker.endpoint, audio=audio, sender_turn=sender_turn):
                    raise RuntimeError("Could not dispatch GOLDEN from the interactive seat")
                sender_ready = monotonic()
                LOG.info("%s: sender dispatched in %.1fs for generation %s",
                         network.session, sender_ready - sender_started, exchange.generation)
                catalog_game = sender.app_id in STANDARD_CATALOG_APP_IDS and phase == "game"
                media_started = last_media = monotonic()
                media_permitted_at = None
                generation_ready = False
                auth_game_ready = False
                next_game_check = monotonic() + 2
                sleep(1)
                while not stopping():
                    # The verified CS2 sender and browser already report media
                    # activity. Keep polling them while Windows initializes CS2.
                    if not catalog_game and not sender.alive():
                        break
                    if phase == "auth" and monotonic() >= next_game_check:
                        # Steam can keep its store window focused after handing
                        # off to the approved game. Do not hold the auth
                        # generation until its full deadline when gameplay is
                        # already visible.
                        try:
                            if sender.observe() == "game":
                                auth_game_ready = True
                                break
                        except TimeoutError:
                            pass
                        next_game_check = monotonic() + 2
                    if setup and sender.steam_authenticated():
                        sleep(5)
                        return sender.steam_authenticated()
                    if phase == "auth" and initial_launch_pending and monotonic() >= next_steam_check:
                        if sender.steam_authenticated():
                            break
                        next_steam_check = monotonic() + 2
                    row = exchange.request("poll")
                    connected = broker.media_connected()
                    if exchange.media_permitted.is_set() and media_permitted_at is None:
                        media_permitted_at = monotonic()
                        LOG.info("%s: browser answer accepted after %.1fs in generation %s",
                                 network.session, media_permitted_at - capture_started,
                                 exchange.generation)
                    if connected:
                        last_media = monotonic()
                    if row.get("retry_requested"):
                        LOG.info("%s: browser requested media retry for %s generation %s (answer=%s, UDP authorized=%s, sender connected=%s)",
                                 network.session, phase, exchange.generation,
                                 bool(row.get("answer")), exchange.media_permitted.is_set(), connected)
                        retry_requested = True
                        break
                    if (phase == "game" and row["observed_frame"] and exchange.media_permitted.is_set()
                            and connected):
                        exchange.request("ready")
                        if not verified_game:
                            first_frame_at = monotonic()
                            LOG.info(
                                "%s: first browser game frame after %.1fs in generation %s "
                                "(sender=%.1fs, answer-to-frame=%s)",
                                network.session, first_frame_at - capture_started,
                                exchange.generation, sender_ready - sender_started,
                                "n/a" if media_permitted_at is None
                                else f"{first_frame_at - media_permitted_at:.1f}s")
                        verified_game = True
                        generation_ready = True
                    if catalog_game and (monotonic() - last_media >= 15 if generation_ready
                                     else monotonic() - media_started >= 75):
                        LOG.warning("%s: catalog game media deadline expired in generation %s (first frame=%s)",
                                    network.session, exchange.generation, generation_ready)
                        break
                    if phase == "auth" and monotonic() >= deadline:
                        raise TimeoutError("Official Windows authentication timed out")
                    sleep(1)
            if sender.app_id in STANDARD_CATALOG_APP_IDS and stopping():
                break
            if not sender.stop():
                raise RuntimeError("Could not stop the previous Windows sender")
            if phase == "auth" and auth_game_ready and not stopping():
                continue
            if phase == "auth" and not stopping():
                # Steam can hand off to another official dialog. Only the
                # window observer may promote the session to game capture.
                waiting = exchange.request("select-phase", phase="auth")
                exchange = WindowsMediaExchange(
                    call, waiting["generation"], network.permit_media_endpoints,
                    network.permit_media_addresses)
                if not initial_launch_pending:
                    next_launch_check = monotonic() + 8
            if phase == "game" and not retry_requested and not stopping():
                if verified_game and not sender.game_running() and launch_game is not None:
                    lobby = exchange.request("select-phase", phase="lobby")
                    exchange = WindowsMediaExchange(
                        call, lobby["generation"], network.permit_media_endpoints,
                        network.permit_media_addresses)
                    phase = "lobby"
                elif not verified_game:
                    row = exchange.request("poll")
                    if (game_capture_retries >= 3 or row.get("offer")
                            or not sender.game_running()):
                        break
                    game_capture_retries += 1
                    deadline = max(deadline, monotonic() + 45)
                    LOG.warning(
                        "%s: Game is still running after capture stopped before its offer, retry %s/3",
                        network.session, game_capture_retries)
                else:
                    deadline = monotonic() + 90
    except SignalingConflict:
        # Closing the browser revokes the lease. Once a game frame was
        # confirmed, that is a normal stop rather than a failed launch.
        if not verified_game:
            raise
    finally:
        try:
            exchange.close()
            try:
                if not sender.stop():
                    raise RuntimeError("Could not stop the Windows sender")
            except (TimeoutError, ConnectionError):
                if sender.app_id not in STANDARD_CATALOG_APP_IDS:
                    raise
                LOG.warning("%s: catalog sender could not be contacted during final VM cleanup", network.session)
        finally:
            with suppress(SignalingConflict):
                exchange.request("revoke")
    return verified_game


def run_pattern(sender, network: WindowsLeaseNetwork, call, generation, stopping, *,
                width=2560, height=1440, duration=180, video_kbps=25000, fec_percent=10):
    """Stream a synthetic dynamic D3D11 pattern through the customer transport."""
    exchange = WindowsMediaExchange(
        call, generation, network.permit_media_endpoints,
        network.permit_media_addresses)
    started = monotonic()
    ready = False
    try:
        with network.signal(exchange) as broker:
            if not sender.start_pattern(
                    broker.endpoint, width=width, height=height, duration=duration,
                    ice_port_range=sender.ice_port_range,
                    video_kbps=video_kbps, fec_percent=fec_percent):
                raise RuntimeError("Could not dispatch the synthetic Windows sender")
            LOG.info("%s: synthetic %sx%s sender dispatched", network.session, width, height)
            deadline = started + duration + 30
            while not stopping() and monotonic() < deadline:
                row = exchange.request("poll")
                connected = broker.media_connected()
                if row.get("retry_requested"):
                    raise RuntimeError("Browser rejected the synthetic media generation")
                if (row.get("observed_frame") and exchange.media_permitted.is_set()
                        and connected):
                    exchange.request("ready")
                    ready = True
                    LOG.info("%s: synthetic browser frame verified after %.2fs",
                             network.session, monotonic() - started)
                    break
                if not sender.alive():
                    raise RuntimeError("Synthetic Windows sender exited before the first frame")
                sleep(1)
            if not ready:
                raise TimeoutError("Synthetic browser media did not produce a decoded frame")
            while not stopping():
                if not sender.alive():
                    break
                sleep(1)
    finally:
        try:
            exchange.close()
            if not sender.stop():
                raise RuntimeError("Could not stop the synthetic Windows sender")
        finally:
            with suppress(SignalingConflict):
                exchange.request("revoke")
    return ready


def run_developer_desktop(sender, network: WindowsLeaseNetwork, media, generation, stopping, *,
                          width=1920, height=1080, video_kbps=20000, fec_percent=10,
                          audio_kbps=128, audio_frame_ms=10, playout_max_ms=20,
                          restart=None, display_disable=None, display_ready=None,
                          configure_dwm=None):
    """Hold one persistent developer desktop until Stop, restart or worker shutdown.

    Closing the browser only drops its media consumer. The VM, profile, game
    libraries and sender remain alive; a reconnect rotates the media generation
    through the same isolated UDP path without touching the guest session.
    """
    from windows_developer import DeveloperMediaExchange, DeveloperMediaReset

    def call(**payload):
        return media(payload)

    claimed = call(operation="claim", generation=generation)
    if not claimed:
        raise SignalingConflict("Developer lease is no longer active")
    generation = claimed["generation"]
    if claimed.get("stop_requested"):
        return False
    sender_failures = 0
    started = monotonic()
    try:
        while not stopping():
            exchange = DeveloperMediaExchange(
                call, generation, network.permit_media_endpoints,
                network.permit_media_addresses)
            reason = None
            try:
                with network.signal(exchange) as broker:
                    if not sender.start_developer(
                            broker.endpoint, width=width, height=height,
                            video_kbps=video_kbps, fec_percent=fec_percent,
                            audio_kbps=audio_kbps, audio_frame_ms=audio_frame_ms,
                            playout_max_ms=playout_max_ms):
                        raise RuntimeError(
                            "Could not dispatch the Developer Full Access sender")
                    LOG.info(
                        "Developer desktop %sx%s sender started in generation %s",
                        width, height, generation)
                    ready_sent = False
                    next_alive = monotonic() + 1.5
                    while not stopping():
                        row = exchange.request("poll")
                        if not row:
                            reason = "conflict"
                            break
                        if row.get("stop_requested"):
                            reason = "stop"
                            break
                        if row.get("restart_requested"):
                            reason = "restart"
                            break
                        if row.get("retry_requested"):
                            reason = "retry"
                            break
                        if (row.get("observed_frame") and exchange.media_permitted.is_set()
                                and broker.media_connected() and not ready_sent):
                            exchange.request("ready")
                            ready_sent = True
                            LOG.info(
                                "Developer desktop %s active after %.1fs in generation %s",
                                network.session, monotonic() - started, generation)
                        if monotonic() >= next_alive:
                            next_alive = monotonic() + 1.5
                            if not sender.alive():
                                reason = "sender_exited"
                                break
                        exchange.closed.wait(0.5)
            except DeveloperMediaReset as error:
                LOG.info("Developer media reset: %s", error)
                try:
                    current = call(operation="poll", generation=generation) or {}
                except Exception:
                    current = {}
                if current.get("stop_requested"):
                    reason = "stop"
                elif current.get("restart_requested"):
                    reason = "restart"
                else:
                    reason = "retry"
            finally:
                exchange.close()
                if not sender.stop():
                    raise RuntimeError("Could not stop the developer Windows sender")
            if reason == "stop":
                return True
            if reason == "retry":
                if stopping():
                    return True
                updated = call(operation="new-generation", generation=generation)
                if not updated:
                    return True
                generation = updated["generation"]
                sender_failures = 0
                continue
            if reason == "restart":
                if display_disable is not None:
                    display_disable()
                call(operation="restarting", generation=generation)
                if restart is None or restart() is not True:
                    raise RuntimeError("Windows developer reboot did not complete")
                if display_ready is not None:
                    display_ready()
                if configure_dwm is not None:
                    configure_dwm()
                call(operation="running", generation=generation)
                updated = call(operation="new-generation", generation=generation)
                if not updated:
                    raise RuntimeError("Developer media could not restart after reboot")
                generation = updated["generation"]
                sender_failures = 0
                LOG.info("Developer desktop restarted in generation %s", generation)
                continue
            if reason == "sender_exited":
                sender_failures += 1
                if sender_failures >= 3:
                    raise RuntimeError(
                        "The developer desktop sender exited three times consecutively")
                updated = call(operation="new-generation", generation=generation)
                if not updated:
                    raise RuntimeError("Developer desktop lease ended after sender exit")
                generation = updated["generation"]
                sleep(1)
                continue
            if stopping():
                return True
            if reason == "conflict":
                return True
    finally:
        if not sender.stop():
            LOG.warning("Developer sender cleanup could not be confirmed")
    return True
