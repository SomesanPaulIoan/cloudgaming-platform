"""Keep a verified GPU-bound Windows guest alive across customer leases."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import re
from uuid import UUID

from windows_interactive import SCRIPTS
from windows_lease_network import WindowsLeaseNetwork
from windows_save_qga import WindowsSaveQga, powershell, ready_agent


PEARL_SHA256 = "cb28b6da97fc762aa62c54ea876217e136dcd2f3278157a6ebf02f4dc7ecf086"
WINDOWS_REDIST_SHA256 = {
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


def install_idle_miner(runtime, idle_user, binary, configuration):
    """Provision the reviewed miner in the isolated permanent system overlay."""
    if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", idle_user):
        raise ValueError("Expected the dedicated idle account")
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
$enrolled = & '{SCRIPTS / enroll}' -SeatUser '{idle_user}' -GenerateCustomerPassword -EnrollPortableSeat -EnrollmentOnly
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
