"""Keep a verified GPU-bound Windows guest alive across customer leases."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import re
from time import monotonic, sleep
from uuid import UUID

from windows_interactive import SCRIPTS
from windows_lease_network import WindowsLeaseNetwork
from windows_save_qga import WindowsSaveQga, powershell, ready_agent
from windows_sender import WINDOWS_REDIST_ASSETS


PEARL_SHA256 = "cb28b6da97fc762aa62c54ea876217e136dcd2f3278157a6ebf02f4dc7ecf086"
WINDOWS_REDIST_SHA256 = {
    "vcredist_2010_x86.exe": "67313b3d1bc86e83091e8de22981f14968f1a7fb12eb7ad467754c40cd94cc3d",
    "vcredist_2010_x64.exe": "cc7ec044218c72a9a15fca2363baed8fc51095ee3b2a7593476771f9eba3d223",
    "vcredist_2013_x86.exe": "a22895e55b26202eae166838edbe2ea6aad00d7ea600c11f8a31ede5cbce2048",
    "vcredist_2013_x64.exe": "e554425243e3e8ca1cd5fe550db41e6fa58a007c74fad400274b128452f38fb8",
    "Microsoft-Windows-NetFx3-OnDemand-Package~31bf3856ad364e35~amd64~~.cab":
        "dc3af93af5c64dc115409437d31018baf2c3c46167806a599124bc905ae512f6",
    "VC_redist.x86.exe": "0c09f2611660441084ce0df425c51c11e147e6447963c3690f97e0b25c55ed64",
    "VC_redist.x64.exe": "cc0ff0eb1dc3f5188ae6300faef32bf5beeba4bdd6e8e445a9184072096b713b",
    "directx_Jun2010_redist.exe": "053f76dcbb28802e23341b6a787e3b0791c0fa5c8d4d011b1044172dbf89c73b",
}


def install_windows_prerequisites(runtime):
    """Install signed Steam prerequisites once in the current permanent boot."""
    scripts = Path(__file__).with_name("guest") / "windows"
    setup = scripts / "Prepare-SteamCommonRedist.ps1"
    destination = SCRIPTS / setup.name
    bundle = SCRIPTS / "WindowsRedist"
    marker = SCRIPTS / "steam-common-redist.ready"
    redist_identity = sha256("\0".join(
        f"{name}={digest}"
        for name, digest in sorted(WINDOWS_REDIST_ASSETS.items())
    ).encode("ascii")).hexdigest()
    redist_marker = SCRIPTS / f"redist-bundle-{redist_identity}.sha256"
    preparer = Path(__file__).with_name("windows-redist")
    with ready_agent(runtime.sockets / "agent.sock") as send:
        WindowsSaveQga._write(send, destination, setup.read_bytes())
        probe = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "RemoteSigned", "-Command", rf"""
try {{
    $result = & '{destination}'
    if ($result -ne 'STEAM_COMMON_REDIST_READY') {{ throw 'Unexpected prerequisite receipt.' }}
    Set-Content -LiteralPath '{marker}' -Value $result -Encoding Ascii
    $result
}} catch {{
    'WINDOWS_PREREQUISITES_MISSING'
}}
"""], timeout=20)
        if probe == "STEAM_COMMON_REDIST_READY":
            WindowsSaveQga._write(send, redist_marker, redist_identity.encode("ascii"))
            return
        if probe != "WINDOWS_PREREQUISITES_MISSING":
            raise RuntimeError("Windows prerequisite probe returned an invalid receipt")
        sources = []
        for name, expected in WINDOWS_REDIST_SHA256.items():
            source = preparer / name
            try:
                content = source.read_bytes()
            except OSError:
                raise RuntimeError(f"Missing signed Windows prerequisite {name}") from None
            if sha256(content).hexdigest() != expected:
                raise RuntimeError(f"Windows prerequisite {name} did not match its release")
            sources.append((name, content))
        powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
            f"$null = [IO.Directory]::CreateDirectory('{bundle}')"], timeout=15)
        for name, content in sources:
            WindowsSaveQga._write(send, bundle / name, content)
        output = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "RemoteSigned", "-Command", rf"""
try {{
    $result = & '{destination}'
    if ($result -ne 'STEAM_COMMON_REDIST_READY') {{ throw 'Unexpected prerequisite receipt.' }}
    Set-Content -LiteralPath '{marker}' -Value $result -Encoding Ascii
    $result
}} catch {{
    'WINDOWS_PREREQUISITES_ERROR: ' + $_.Exception.GetType().Name + ': ' + $_.Exception.Message
}} finally {{
    Remove-Item -LiteralPath '{bundle}' -Recurse -Force -ErrorAction SilentlyContinue
}}
"""], timeout=600)
        if output != "STEAM_COMMON_REDIST_READY":
            raise RuntimeError(output or "Windows did not install the signed Steam prerequisites")
        WindowsSaveQga._write(send, redist_marker, redist_identity.encode("ascii"))


def configure_dwm_frame_rate(runtime):
    """Raise and reload the headless DWM composition ceiling to 60 FPS."""
    with ready_agent(runtime.sockets / "agent.sock") as send:
        output = powershell(send, [
            "-NoProfile", "-NonInteractive", "-Command", r"""
$ErrorActionPreference = 'Stop'
$terminal = 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations'
$dwm = 'HKLM:\SOFTWARE\Microsoft\Windows\Dwm'
$root = 'C:\ProgramData\CloudGamingState\Dwm'
$marker = Join-Path $root 'dwm-frame-interval-60.state'
$null = [IO.Directory]::CreateDirectory($root)
Set-ItemProperty -LiteralPath $terminal -Name DWMFRAMEINTERVAL `
    -Type DWord -Value 15
New-Item -Path $dwm -Force | Out-Null
Set-ItemProperty -LiteralPath $dwm -Name DWMFRAMEINTERVAL `
    -Type DWord -Value 15
$terminalValue = (Get-ItemProperty -LiteralPath $terminal -Name DWMFRAMEINTERVAL).DWMFRAMEINTERVAL
$dwmValue = (Get-ItemProperty -LiteralPath $dwm -Name DWMFRAMEINTERVAL).DWMFRAMEINTERVAL
if ($terminalValue -ne 15 -or $dwmValue -ne 15) {
    throw 'DWMFRAMEINTERVAL was not persisted in both headless composition paths.'
}
$boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToFileTimeUtc()
$current = @(Get-Process dwm -ErrorAction SilentlyContinue)
$state = if (Test-Path -LiteralPath $marker -PathType Leaf) {
    [IO.File]::ReadAllText($marker).Trim()
} else {
    ''
}
$currentIdentity = [string]$boot + ':' + (($current | Sort-Object Id |
    ForEach-Object { $_.Id.ToString() }) -join ',')
if ($current.Count -gt 0 -and $state -eq $currentIdentity) {
    'DWM_FRAME_INTERVAL_60'
    return
}
# The registry limit is read when DWM starts. Windows does not reload it for
# the existing headless compositor, so recycle DWM once per boot before the
# warm seat can accept a customer or launch a capture session.
if ($current.Count -gt 0) {
    $current | Stop-Process -Force
}
$deadline = [DateTime]::UtcNow.AddSeconds(20)
do {
    Start-Sleep -Milliseconds 250
    $replacement = @(Get-Process dwm -ErrorAction SilentlyContinue)
} while ($replacement.Count -eq 0 -and [DateTime]::UtcNow -lt $deadline)
if ($replacement.Count -eq 0) {
    throw 'DWM did not restart after applying its 60 FPS ceiling.'
}
Start-Sleep -Seconds 3
$replacement = @(Get-Process dwm -ErrorAction SilentlyContinue)
if ($replacement.Count -eq 0) {
    throw 'DWM exited while applying its 60 FPS ceiling.'
}
$identity = [string]$boot + ':' + (($replacement | Sort-Object Id |
    ForEach-Object { $_.Id.ToString() }) -join ',')
[IO.File]::WriteAllText($marker, $identity, [Text.ASCIIEncoding]::new())
'DWM_FRAME_INTERVAL_60'
"""], timeout=30)
    if output != "DWM_FRAME_INTERVAL_60":
        raise RuntimeError("Windows did not configure the 60 FPS DWM ceiling")


def install_steam_client_service(runtime):
    """Install Steam Client Service once as SYSTEM before customer consoles exist."""
    with ready_agent(runtime.sockets / "agent.sock") as send:
        output = powershell(send, ["-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "RemoteSigned", "-Command", r"""
$ErrorActionPreference = 'Stop'
$source = 'C:\Program Files (x86)\Steam\bin\steamservice.exe'
if (!(Test-Path -LiteralPath $source -PathType Leaf)) {
    $key = 'HKLM:\SOFTWARE\WOW6432Node\Valve\Steam'
    $root = (Get-ItemProperty -LiteralPath $key -Name InstallPath -ErrorAction Stop).InstallPath
    if (!$root -or !(Test-Path -LiteralPath $root -PathType Container)) {
        throw 'Steam InstallPath is missing.'
    }
    $source = Join-Path $root 'bin\steamservice.exe'
}
$signature = Get-AuthenticodeSignature -LiteralPath $source
if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {
    throw 'Steam Client Service source is not signed by Valve.'
}
$serviceName = 'Steam Client Service'
$service = Get-CimInstance Win32_Service -Filter "Name='$serviceName'"
$installed = 'C:\Program Files (x86)\Common Files\Steam\steamservice.exe'
if (!$service -or $service.PathName -notmatch [regex]::Escape($installed)) {
    $process = Start-Process -FilePath $source -ArgumentList '/install' `
        -PassThru -WindowStyle Hidden
    if (!$process.WaitForExit(60000)) {
        Stop-Process -InputObject $process -Force
        throw 'Steam Client Service installation timed out.'
    }
    if ($process.ExitCode -ne 0) {
        throw "Steam Client Service installation failed with $($process.ExitCode)."
    }
    $service = Get-CimInstance Win32_Service -Filter "Name='$serviceName'"
}
if (!$service -or $service.PathName -notmatch [regex]::Escape($installed)) {
    throw 'Steam Client Service was not installed system-wide.'
}
$serviceSignature = Get-AuthenticodeSignature -LiteralPath $installed
if ($serviceSignature.Status -ne 'Valid' -or
        $serviceSignature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {
    throw 'Installed Steam Client Service is not signed by Valve.'
}
Set-Service -Name $serviceName -StartupType Manual
'STEAM_CLIENT_SERVICE_READY'
"""], timeout=120)
    if output != "STEAM_CLIENT_SERVICE_READY":
        raise RuntimeError(output or "Steam Client Service did not initialize")


def bootstrap_native_steam(runtime):
    """Download the full machine-wide Steam client before customer consoles
    exist. The golden carries only the signed bootstrap, so running it once
    here keeps the first customer launch off the download path.
    """
    with ready_agent(runtime.sockets / "agent.sock") as send:
        output = powershell(send, ["-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "RemoteSigned", "-Command", r"""
$ErrorActionPreference = 'Stop'
$steam = 'C:\Program Files (x86)\Steam\Steam.exe'
$signature = Get-AuthenticodeSignature -LiteralPath $steam
if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {
    throw 'The machine-wide Steam bootstrap is not signed by Valve.'
}
$process = Start-Process -FilePath $steam -ArgumentList '-cef-force-accessibility' `
    -PassThru -WindowStyle Hidden
$until = [DateTime]::UtcNow.AddSeconds(150)
while ([DateTime]::UtcNow -lt $until) {
    if ((Get-Process -Name steamwebhelper -ErrorAction SilentlyContinue) -or
        (Test-Path -LiteralPath 'C:\Program Files (x86)\Steam\bin\cef\cef.win64\steamwebhelper.exe' -PathType Leaf)) {
        break
    }
    Start-Sleep -Seconds 2
}
if (!(Test-Path -LiteralPath 'C:\Program Files (x86)\Steam\bin\cef\cef.win64\steamwebhelper.exe' -PathType Leaf)) {
    Stop-Process -Name steam,steamwebhelper -Force -ErrorAction SilentlyContinue
    throw 'Steam client bootstrap did not complete.'
}
Stop-Process -Name steam,steamwebhelper -Force -ErrorAction SilentlyContinue
'STEAM_CLIENT_BOOTSTRAPPED'
"""], timeout=180)
    if output != "STEAM_CLIENT_BOOTSTRAPPED":
        raise RuntimeError(output or "Steam client bootstrap did not initialize")


def ensure_idle_console(runtime, idle_user):
    """Recover a booted permanent seat whose LogonUI has no user token.

    Windows can return WTSQueryUserToken error 1008 while the console is
    still on LogonUI. In that state no source account owns a token, so the
    normal source-to-target switch cannot run. Arm the already-enrolled idle
    account from the LSA secret and reboot once; never place a password in
    the registry or on the controller.
    """
    if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", idle_user):
        raise ValueError("Expected a limited idle Windows account")
    assets = Path(__file__).with_name("guest") / "windows"
    root = SCRIPTS
    with ready_agent(runtime.sockets / "agent.sock", timeout=120) as send:
        for name in ("CustomerConsole.cs", "Enable-QAPilotAutologon.ps1"):
            WindowsSaveQga._write(send, root / name, (assets / name).read_bytes())
        probe = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "RemoteSigned", "-Command", rf"""
Add-Type -Path '{root / 'CustomerConsole.cs'}'
$idle = Get-LocalUser -Name '{idle_user}'
if (!$idle -or !$idle.Enabled) {{ throw 'The idle account is unavailable.' }}
[CustomerConsole]::DescribeConsole($idle.SID.Value)
"""], timeout=30)
        rebooted = not probe.endswith("-verified") or "-administrator" in probe
        if rebooted:
            armed = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                "RemoteSigned", "-Command", rf"""
$ErrorActionPreference='Stop'
$idle = Get-LocalUser -Name '{idle_user}'
if (!$idle.Enabled -or $idle.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {{
    throw 'Expected an enabled limited idle account.'
}}
$settings = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
Set-ItemProperty -LiteralPath $settings -Name DefaultUserName -Value '{idle_user}'
Set-ItemProperty -LiteralPath $settings -Name DefaultDomainName -Value $env:COMPUTERNAME
Set-ItemProperty -LiteralPath $settings -Name AutoAdminLogon -Value '1'
Set-ItemProperty -LiteralPath $settings -Name ForceAutoLogon -Value '1'
'IDLE_CONSOLE_REBOOT_ARMED'
"""], timeout=60)
            if armed != "IDLE_CONSOLE_REBOOT_ARMED":
                raise RuntimeError("Windows did not arm the idle console recovery")
            send("guest-exec", {
                "path": r"C:\Windows\System32\shutdown.exe",
                "arg": ["/r", "/f", "/t", "0"],
                "capture-output": False,
            })
    if not rebooted:
        return
    sleep(15)
    deadline = monotonic() + 300
    result = ""
    while monotonic() < deadline:
        try:
            with ready_agent(runtime.sockets / "agent.sock", timeout=45) as send:
                result = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                    "RemoteSigned", "-Command", rf"""
Add-Type -Path '{root / 'CustomerConsole.cs'}'
$idle = Get-LocalUser -Name '{idle_user}'
[CustomerConsole]::DescribeConsole($idle.SID.Value)
"""], timeout=60)
        except (OSError, TimeoutError, RuntimeError) as error:
            result = f"QGA_RETRY:{type(error).__name__}"
            sleep(2)
            continue
        if result.endswith("-verified") and "-administrator" not in result:
            return
        sleep(2)
    raise RuntimeError(f"Idle console recovery failed: {result}")


def ensure_idle_account(runtime, idle_user):
    """Create and enroll the limited idle account before console recovery."""
    if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", idle_user):
        raise ValueError("Expected a limited idle Windows account")
    assets = Path(__file__).with_name("guest") / "windows"
    root = SCRIPTS
    with ready_agent(runtime.sockets / "agent.sock", timeout=120) as send:
        WindowsSaveQga._write(send, root / "Enable-QAPilotAutologon.ps1",
                              (assets / "Enable-QAPilotAutologon.ps1").read_bytes())
        output = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "RemoteSigned", "-Command", rf"""
$ErrorActionPreference='Stop'
$idle = Get-LocalUser -Name '{idle_user}' -ErrorAction SilentlyContinue
$created = $false
if (!$idle) {{
    $initial = [guid]::NewGuid().ToString('N') + 'Aa9!'
    $idle = New-LocalUser -Name '{idle_user}' -Description 'CloudGaming idle mining seat' `
        -PasswordNeverExpires -Password (ConvertTo-SecureString $initial -AsPlainText -Force)
    Remove-Variable initial
    Add-LocalGroupMember -SID 'S-1-5-32-545' -Member $idle
    $created = $true
}}
if (!$idle.Enabled -or $idle.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {{
    throw 'Expected an enabled limited idle account.'
}}
$enroll = '{root / 'Enable-QAPilotAutologon.ps1'}'
if ($created) {{
    $settings = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
    Set-ItemProperty -LiteralPath $settings -Name AutoAdminLogon -Value '0'
    Set-ItemProperty -LiteralPath $settings -Name ForceAutoLogon -Value '0'
    Remove-ItemProperty -LiteralPath $settings -Name DefaultPassword -ErrorAction SilentlyContinue
    $result = & $enroll -SeatUser '{idle_user}' -GenerateCustomerPassword `
        -EnrollPortableSeat
    if ($result -ne 'CUSTOMER_AUTOLOGON_CONFIGURED') {{
        throw 'Idle Windows autologon enrollment failed.'
    }}
}}
'IDLE_ACCOUNT_READY'
"""], timeout=90)
        if output != "IDLE_ACCOUNT_READY":
            raise RuntimeError("Windows did not prepare the idle account")


def install_idle_miner(runtime, idle_user, binary, configuration):
    """Provision the reviewed miner in the isolated permanent system overlay."""
    if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", idle_user):
        raise ValueError("Expected the dedicated idle account")
    ensure_idle_account(runtime, idle_user)
    ensure_idle_console(runtime, idle_user)
    image = binary.read_bytes()
    if sha256(image).hexdigest() != PEARL_SHA256:
        raise RuntimeError("The idle miner binary does not match the reviewed release")
    scripts = Path(__file__).with_name("guest") / "windows"
    setup = "Initialize-QAPearlSeat.ps1"
    enroll = "Enable-QAPilotAutologon.ps1"
    control = "Control-QAPearlSeat.ps1"
    with ready_agent(runtime.sockets / "agent.sock") as send:
        for name in (setup, enroll, control, "CustomerConsole.cs", "Start-WarmPearl.ps1",
                     "Switch-PortableSeatConsole.ps1"):
            WindowsSaveQga._write(send, SCRIPTS / name, (scripts / name).read_bytes())
        staged = SCRIPTS / "warm-pearl-staged.exe"
        private_config = SCRIPTS / "warm-pearl-staged.json"
        try:
            WindowsSaveQga._write(send, staged, image)
            WindowsSaveQga._write(send, private_config, configuration.read_bytes())
            output = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                "RemoteSigned", "-Command", rf"""
$ErrorActionPreference = 'Stop'
try {{
Set-StorageSetting -NewDiskPolicy OnlineAll
if ((Get-StorageSetting).NewDiskPolicy -ne 'OnlineAll') {{
    throw 'The permanent seat did not enable online hotplug storage.'
}}
Add-Type -Path '{SCRIPTS / 'CustomerConsole.cs'}'
# Windows Defender can quarantine the publisher's mining binary after a
# definition update. Keep the operator-approved, SHA-256-verified executable
# readable without weakening Defender globally. The hardened warm seat has
# Defender disabled by policy, so the exclusion is best-effort and must not
# fail provisioning when the Defender service is unavailable.
$defenderRunning = ((Get-Service -Name WinDefend -ErrorAction SilentlyContinue).Status -eq 'Running')
if ($defenderRunning) {{
    try {{
        $minerExclusion = 'C:\ProgramData\CloudGamingV2\Pearl\miner.exe'
        if ($minerExclusion -notin @((Get-MpPreference).ExclusionPath)) {{
            Add-MpPreference -ExclusionPath $minerExclusion
        }}
        if ($minerExclusion -notin @((Get-MpPreference).ExclusionProcess)) {{
            Add-MpPreference -ExclusionProcess $minerExclusion
        }}
    }} catch {{
        # Defender can be disabled by the seat hardening policy; the reviewed
        # miner is still verified by its pinned SHA-256 before execution.
    }}
}}
$idle = Get-LocalUser -Name '{idle_user}' -ErrorAction SilentlyContinue
if (!$idle) {{
    $initial = [guid]::NewGuid().ToString('N') + 'Aa9!'
    $idle = New-LocalUser -Name '{idle_user}' -Description 'CloudGaming idle mining seat' `
        -PasswordNeverExpires -Password (ConvertTo-SecureString $initial -AsPlainText -Force)
    Remove-Variable initial
    Add-LocalGroupMember -SID 'S-1-5-32-545' -Member $idle
}}
if (!$idle.Enabled -or $idle.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {{
    throw 'Expected an enabled limited idle account'
}}
$enrolled = & '{SCRIPTS / enroll}' -SeatUser '{idle_user}' -UseStoredSeatPassword -EnrollPortableSeat -EnrollmentOnly
if ($enrolled -ne 'CUSTOMER_ACCOUNT_ENROLLED') {{ throw 'The idle Windows secret was not enrolled.' }}
if (![CustomerConsole]::IsOwnedBy($idle.SID.Value)) {{
    $source = @('pcg-client') | Where-Object {{
        $candidate = Get-LocalUser -Name $_ -ErrorAction SilentlyContinue
        $candidate -and [CustomerConsole]::IsOwnedBy($candidate.SID.Value)
    }} | Select-Object -First 1
    if (!$source) {{ throw 'No verified source account owns the boot console.' }}
    $settings = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
    $current = Get-ItemProperty -LiteralPath $settings
    if ($current.AutoAdminLogon -eq '1' -and $current.DefaultUserName -cne $source) {{
        throw 'Unexpected automatic logon owner for the boot console.'
    }}
    Set-ItemProperty -LiteralPath $settings -Name AutoAdminLogon -Value '0'
    Set-ItemProperty -LiteralPath $settings -Name ForceAutoLogon -Value '0'
    Remove-ItemProperty -LiteralPath $settings -Name DefaultPassword -ErrorAction SilentlyContinue
    & '{SCRIPTS / enroll}' -SeatUser '{idle_user}' -UseStoredSeatPassword | Out-Null
    & '{SCRIPTS / 'Switch-PortableSeatConsole.ps1'}' -SourceUser $source -TargetUser '{idle_user}' | Out-Null
}}
if (![CustomerConsole]::IsOwnedBy($idle.SID.Value)) {{ throw 'The verified idle console was not available at boot.' }}
$result = & '{SCRIPTS / setup}' -StagedMiner '{staged}' -PrivateConfig '{private_config}' -IdleUser '{idle_user}'
Copy-Item -LiteralPath '{SCRIPTS / control}' -Destination 'C:\ProgramData\CloudGamingV2'
$result
}} catch {{
    'IDLE_SEAT_ERROR: ' + $_.Exception.Message
}}
"""], timeout=200)
            if output.startswith("IDLE_SEAT_ERROR: "):
                raise RuntimeError(output)
            if output != "PEARL_INTERACTIVE_STAGED":
                raise RuntimeError("Windows did not confirm Pearl installation")
        finally:
            powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
                f"[IO.File]::Delete('{staged}'); [IO.File]::Delete('{private_config}')"])


class WindowsWarmBootstrap:
    def __init__(self, worker, request, gpu_scope, provision):
        if worker.save_seat is not None:
            raise ValueError("The permanent system disk must not load a catalog profile")
        if not isinstance(request.session, UUID) or request.guest != "windows11":
            raise ValueError("Expected a dedicated Windows machine identity")
        self.worker = worker
        self.request = request
        self.gpu_scope = gpu_scope
        self.provision = provision

    @contextmanager
    def running(self):
        machine = self.request.session
        # The hardware fence spans the system guest lifetime. Per-customer
        # leases only change inside the guest and its existing namespace.
        with self.gpu_scope():
            token = None
            warm = None
            try:
                token = self.worker.start(self.request)
                runtime = self.worker.launcher.load_running(machine, token)

                def verify_owner():
                    if runtime.process is not None and runtime.process.poll() is not None:
                        raise RuntimeError(f"Permanent Windows QEMU exited ({runtime.process.returncode})")
                    self.worker.launcher.load_running(machine, token)

                if getattr(runtime, "windows_profile", None) is not None:
                    raise RuntimeError("The permanent VM booted from a customer system disk")
                WindowsLeaseNetwork(runtime, machine).prepare()
                warm = self.provision(runtime, verify_owner)
                if warm.runtime is not runtime:
                    raise RuntimeError("The warm runtime belongs to a different machine")
                if not warm.seat.idle():
                    raise RuntimeError("The permanent Windows guest has not confirmed idle mining")
                yield warm
            finally:
                if token is None:
                    token = next((owner for item, owner, _ in self.worker.leases.active()
                                  if item.session == machine), None)
                stopped = token is None or self.worker.stop(machine, token)
                if not stopped:
                    raise RuntimeError("Could not release the permanent Windows machine")
                if warm is not None and warm.active_session is not None:
                    raise RuntimeError("The permanent VM still has an attached customer lease")
