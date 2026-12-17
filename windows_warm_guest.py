"""Run the isolated Steam, GTA and Vault lifecycle on a persistent guest."""
import json
from hashlib import sha256
import logging
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID, uuid4

from windows_interactive import SCRIPTS, WindowsInteractiveSeat
from windows_lease_network import GUEST_SAVE_ENDPOINT
from windows_save_qga import WindowsSaveQga, powershell, ready_agent
from windows_sender import WindowsSender
from windows_worker import WindowsGameCloseTimeout
from windows_games import STANDARD_CATALOG_APP_IDS


LOG = logging.getLogger(__name__)


class WindowsWarmGuest:
    def __init__(self, runtime, egress, verify_owner, issue_grant, username, games):
        self.runtime = runtime
        self.egress = egress
        self.verify_owner = verify_owner
        self.username_value = username
        self.games = games
        self.lease = None
        self.developer_lease = None
        self.vault = WindowsSaveQga(
            self._runtime, issue_grant, verify_runtime=self._verify_runtime)

    def username(self, account):
        if type(account) is not int or account < 1:
            raise ValueError("Expected an authorized catalog account ID")
        if self.username_value is None:
            raise ValueError("Expected a dedicated Windows customer account")
        return self.username_value

    def _runtime(self, session, token):
        self.verify_owner()
        if self.lease is None or (session, token) != (self.lease.session, self.lease.token):
            raise RuntimeError("The Vault grant belongs to another Windows lease")
        return self.runtime

    def _verify_runtime(self, runtime, session, token):
        if self._runtime(session, token) is not runtime:
            raise RuntimeError("The Vault socket belongs to another Windows machine")

    def enroll_account(self, account, password):
        self.verify_owner()
        username = self.username(account)
        if not isinstance(password, str) or not 12 <= len(password) <= 256:
            raise ValueError("Expected a stable portable seat password")
        name = "Enable-QAPilotAutologon.ps1"
        script = Path(__file__).with_name("guest") / "windows" / name
        secret = SCRIPTS / f"enroll-secret-{uuid4().hex}.txt"
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            WindowsSaveQga._write(send, SCRIPTS / name, script.read_bytes())
            WindowsSaveQga._write(send, secret, password.encode("utf-8"))
        sender = WindowsSender(self.runtime, username, self.egress)
        receipt = sender.invoke(rf"""
try {{
$user = Get-LocalUser -Name '{username}' -ErrorAction SilentlyContinue
if (!$user) {{
    $initial = [guid]::NewGuid().ToString('N') + 'Aa9!'
    $user = New-LocalUser -Name '{username}' -Description 'CloudGaming managed seat' -PasswordNeverExpires `
        -Password (ConvertTo-SecureString $initial -AsPlainText -Force)
    Remove-Variable initial
    try {{
        Add-LocalGroupMember -SID 'S-1-5-32-545' -Member $user
    }} catch {{
        Remove-LocalUser -SID $user.SID
        throw
    }}
}} else {{
    if (!$user.Enabled -or $user.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {{
        throw 'Unexpected account in the reserved CloudGaming namespace.'
    }}
    if ($user.Description -cne 'CloudGaming managed seat') {{
        Set-LocalUser -Name '{username}' -Description 'CloudGaming managed seat'
    }}
}}
$enrolled = & '{SCRIPTS / name}' -SeatUser '{username}' -PortablePasswordFile '{secret}' -EnrollPortableSeat -EnrollmentOnly
if ($enrolled -ne 'CUSTOMER_ACCOUNT_ENROLLED') {{ throw 'The Windows user secret was not enrolled.' }}
$key = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$($user.SID.Value)"
$base = Join-Path $env:SystemDrive ('Users\' + $user.Name)
if (!(Test-Path -LiteralPath $key) -or !(Test-Path -LiteralPath $base -PathType Container)) {{
    'CUSTOMER_ACCOUNT_NEEDS_PROFILE'
}} else {{
    'CUSTOMER_ACCOUNT_ENROLLED'
}}
}} catch {{
    'ACCOUNT_ENROLL_ERROR: ' + $_.Exception.Message
}}
finally {{
    [IO.File]::Delete('{secret}')
}}
""")
        if receipt.startswith("ACCOUNT_ENROLL_ERROR: "):
            raise RuntimeError(receipt)
        if receipt not in ("CUSTOMER_ACCOUNT_ENROLLED", "CUSTOMER_ACCOUNT_CREATED",
                           "CUSTOMER_ACCOUNT_NEEDS_PROFILE"):
            raise RuntimeError("Windows did not enroll the dedicated customer account")
        return receipt != "CUSTOMER_ACCOUNT_ENROLLED"

    def _ensure_customer_tasks(self, sender):
        register = "Register-CustomerGtaTasks.ps1"
        source = Path(__file__).with_name("guest") / "windows" / register
        task_sources = (
            "Control-CustomerGta.ps1", "Start-QAGame.ps1", "Get-QAGameImage.ps1",
            "Get-CustomerStreamWindow.ps1", "Observe-CustomerWindow.ps1",
            "QAPilotSendInput.cs", "PilotGst.cs", "CustomerConsole.cs",
            "Test-QAWebRtc.ps1", "Run-QAPilotInput.ps1", "Test-QAGraphics.ps1",
            register,
        )
        contents = {
            name: (source.parent / name).read_bytes() for name in task_sources
        }
        task_identity = sha256(b"".join(
            name.encode() + b"\0" + content
            for name, content in sorted(contents.items())
        )).hexdigest()
        task_state = (task_identity, self.username_value)
        if getattr(self.runtime, "customer_tasks_state", None) == task_state:
            return task_identity
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            WindowsSaveQga._write(send, SCRIPTS / register, source.read_bytes())
        marker = SCRIPTS / f"tasks-{task_identity}.sha256"
        receipt = sender.invoke(rf"""
$ErrorActionPreference = 'Stop'
$taskPath = '\CloudGaming\Customer\'
$expected = @('StartGta', 'StopGta', 'ObserveWindow')
$present = @($expected | Where-Object {{
    try {{ Get-ScheduledTask -TaskPath $taskPath -TaskName $_ -ErrorAction Stop | Out-Null; $true }}
    catch {{ $false }}
}})
if ((Test-Path -LiteralPath '{marker}' -PathType Leaf) -and
    $present.Count -eq $expected.Count) {{
    'CUSTOMER_TASKS_READY'
}} else {{
    & '{SCRIPTS / register}' -SeatUser '{self.username_value}' -BundleIdentity '{task_identity}'
}}
""", command_timeout=75)
        if receipt != "CUSTOMER_TASKS_READY":
            raise RuntimeError("Windows did not register the customer task bundle")
        self.runtime.customer_tasks_state = task_state
        return task_identity

    def prewarm(self, sender, *, gta_prerequisites=False):
        """Populate reusable guest assets before the customer requests a lease."""
        self.verify_owner()
        if sender.runtime is not self.runtime or sender.username != self.username_value:
            raise RuntimeError("Guest prewarm belongs to another Windows seat")
        sender.install_capture_scripts(story_mode=True)
        self._ensure_customer_tasks(sender)
        self._initialize_customer_profile(sender)
        if gta_prerequisites:
            if sender.app_id != 3240220 or sender.app_id not in self.games:
                raise RuntimeError("GTA prewarm requires the reviewed GTA library")
            sender.prepare_gta_prerequisites()
            self.runtime.gta_prerequisites_ready = True

    def _initialize_customer_profile(self, sender):
        """Log the seat in once natively so its portable profile can be seeded
        from an initialized tree instead of the raw C:\\Users\\Default copy that
        makes the first portable logon stall during the console switch."""
        name = "Initialize-QACustomerProfile.ps1"
        script = Path(__file__).with_name("guest") / "windows" / name
        with ready_agent(self.runtime.sockets / "agent.sock") as send:
            WindowsSaveQga._write(send, SCRIPTS / name, script.read_bytes())
            command = (f"try {{ & '{SCRIPTS / name}' -SeatUser '{self.username_value}' "
                       f"-IdleUser 'pcg-idle' }} "
                       f"catch {{ 'PROFILE_INIT_ERROR: ' + $_.Exception.Message }}")
            result = powershell(send, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                                       "RemoteSigned", "-Command", command], timeout=200)
        if result.startswith("PROFILE_INIT_ERROR: "):
            raise RuntimeError(result)
        if result not in ("CUSTOMER_PROFILE_INITIALIZED", "CUSTOMER_PROFILE_ALREADY_INITIALIZED"):
            raise RuntimeError("The Windows seat profile prewarm did not confirm")

    def prepare_pattern(self, session, account, username, app_id, ice_port_range=None):
        """Prepare a limited profile for the generated dynamic-pattern sender."""
        self.verify_owner()
        if (self.lease is not None or not isinstance(session, UUID)
                or type(account) is not int or account < 1
                or username != self.username(account) or app_id not in self.games):
            raise RuntimeError("Expected an exclusive synthetic QA lease")
        sender = WindowsSender(self.runtime, username, self.egress,
                               app_id=app_id, ice_port_range=ice_port_range)
        sender.install_capture_scripts(story_mode=True)
        sender.synchronize_clock()
        if not sender.configure():
            raise RuntimeError("The synthetic QA seat did not configure its egress")
        return sender

    def prepare_developer(self, session, username, lease):
        """Prepare the isolated administrator desktop and its game libraries."""
        self.verify_owner()
        if (self.lease is not None or self.developer_lease is not None
                or not isinstance(session, UUID) or username != "pcg-dev"):
            raise RuntimeError("Expected one exclusive Developer Full Access lease")
        developer = _DeveloperLease(self, session, username, lease)
        self.developer_lease = developer
        return developer.prepare()

    def cleanup_developer(self, session, username):
        self.verify_owner()
        developer = self.developer_lease
        if developer is None:
            return True
        if (session, username) != (developer.session, developer.username):
            raise RuntimeError("Developer cleanup belongs to another lease")
        result = developer.cleanup()
        self.developer_lease = None
        return result

    def reboot_developer(self, session):
        self.verify_owner()
        developer = self.developer_lease
        if developer is None or developer.session != session:
            raise RuntimeError("Developer reboot belongs to another lease")
        return developer.reboot()

    def prepare(self, session, account, username, setup, app_id):
        self.verify_owner()
        if (self.lease is not None or not isinstance(session, UUID)
                or type(setup) is not bool or username != self.username(account)):
            raise RuntimeError("Expected an exclusive Windows customer account")
        if app_id not in self.games:
            raise ValueError("Unsupported warm Windows catalog title")
        if app_id in STANDARD_CATALOG_APP_IDS and setup:
            raise RuntimeError("Installed catalog games do not support the Windows setup mode")
        lease_type = _StandardCustomerLease if app_id in STANDARD_CATALOG_APP_IDS else _CustomerLease
        self.lease = lease_type(self, session, account, username, setup, app_id=app_id)
        return self.lease.prepare()

    def launch_game(self, session, username, app_id):
        self.verify_owner()
        lease = self.lease
        if (lease is None or (session, username) != (lease.session, lease.username)
                or lease.app_id != app_id):
            raise RuntimeError("Game launch belongs to another Windows lease")
        return lease.launch_game()

    def cleanup(self, session, account, username, setup, app_id):
        self.verify_owner()
        lease = self.lease
        if lease is None:
            return True
        if ((session, account, username, setup, app_id) !=
                (lease.session, lease.account, lease.username, lease.setup, lease.app_id)):
            raise RuntimeError("Windows cleanup belongs to another lease")
        lease.cleanup()
        self.lease = None
        return True


class _CustomerLease:
    def __init__(self, host, session, account, username, setup, *, app_id=3240220):
        if app_id != 3240220:
            raise ValueError("Expected a GTA customer lease")
        self.host = host
        self.session = session
        self.account = account
        self.username = username
        self.setup = setup
        self.app_id = app_id
        self.token = uuid4()
        ice_port_range = getattr(host, "ice_port_range", None)
        if not isinstance(ice_port_range, tuple):
            ice_port_range = None
        self.sender = WindowsSender(host.runtime, username, host.egress,
                                    ice_port_range=ice_port_range)
        self.interactive = WindowsInteractiveSeat(
            username, lambda *_: self.sender.stop(),
            home=r"P:\Profile\Windows",
        )
        self.save_seat = None
        self.restore_verified = False
        self.checkpoint_verified = False
        self.launch_attempted = False

    def prepare(self):
        started = monotonic()
        self.sender.install_capture_scripts(story_mode=True)
        capture_scripts_ready = monotonic()
        self.sender.synchronize_clock()
        if not self.sender.configure():
            raise RuntimeError("The Windows login session did not configure its egress")
        self.host._ensure_customer_tasks(self.sender)
        tasks_ready = monotonic()
        library_ready = tasks_ready
        prerequisites_ready = tasks_ready
        restore_ready = tasks_ready
        if not self.setup:
            spec = self.host.games[self.app_id]
            if not self.sender.mount_library(spec["build"]):
                raise RuntimeError("The Enhanced library did not mount")
            library_ready = monotonic()
            if not getattr(self.host.runtime, "gta_prerequisites_ready", False):
                self.sender.prepare_gta_prerequisites()
                self.host.runtime.gta_prerequisites_ready = True
            prerequisites_ready = monotonic()
            self.sender.prepare_gta_steam_update()
            steam_update_ready = monotonic()
            self.save_seat = self.host.vault.prepare(self.session, self.token,
                self.interactive.profiles(self.session, self.token), GUEST_SAVE_ENDPOINT,
                spec["build"])
            receipt = self.save("Restore")
            if (receipt.get("status") != "RESTORED" or type(receipt.get("count")) is not int
                    or not 0 <= receipt["count"] <= 96):
                raise RuntimeError("Windows did not verify the Vault restore")
            self.restore_verified = True
            restore_ready = monotonic()
        steam_started = self.interactive.start_steam(self.host.runtime)
        LOG.info(
            "GTA lease %s timings: capture-scripts=%.2fs tasks=%.2fs "
            "library=%.2fs prerequisites=%.2fs steam-update=%.2fs vault-restore=%.2fs steam=%.2fs",
            self.session, capture_scripts_ready - started, tasks_ready - capture_scripts_ready,
            library_ready - tasks_ready, prerequisites_ready - library_ready,
            steam_update_ready - prerequisites_ready, restore_ready - steam_update_ready,
            monotonic() - restore_ready)
        return steam_started

    def save(self, action, *, active=False):
        args = self.save_seat.args(action)
        if action == "Checkpoint":
            self.host.vault.refresh_grant(self.session, self.token)
            args.append("-AllowActiveCheckpoint" if active else "-ClearCommittedLocalSaves")
        return json.loads(self.host.vault.run_powershell(self.session, self.token, args))

    def checkpoint(self, *, active=False):
        receipt = self.save("Checkpoint", active=active)
        if receipt.get("status") != "NO_LOCAL_SAVE" and (
                receipt.get("status") != "COMMITTED" or str(UUID(receipt["id"])) != receipt["id"]):
            raise RuntimeError("Windows did not verify the Vault checkpoint")

    def launch_game(self):
        if not self.restore_verified:
            raise RuntimeError("GTA launch requires a verified Vault restore")
        self.launch_attempted = True
        started = monotonic()
        if not self.interactive.start(self.session, self.token, self.host.runtime):
            raise RuntimeError("Windows did not dispatch GTA")
        content = self.sender.wait_for_gta_content()
        LOG.info("GTA content preflight %s: %s after %.2fs",
                 self.session, content, monotonic() - started)
        return True

    def cleanup(self):
        started = monotonic()
        if not self.sender.stop():
            raise RuntimeError("The previous Windows sender is still active")
        sender_stopped = monotonic()
        if self.launch_attempted:
            runtime = self.host.runtime
            try:
                closed = self.interactive.stop(self.session, self.token, runtime)
            except WindowsGameCloseTimeout:
                if not self.restore_verified:
                    raise
                self.checkpoint(active=True)
                closed = self.interactive.stop(self.session, self.token, runtime, force_close=True)
            if not closed:
                raise RuntimeError("Windows did not confirm GTA closure")
        game_closed = monotonic()
        if self.restore_verified and not self.checkpoint_verified:
            self.checkpoint()
            self.checkpoint_verified = True
        checkpointed = monotonic()
        result = self.sender.invoke(rf"""
$ErrorActionPreference = 'Stop'
try {{
$principal = Get-LocalUser -Name '{self.username}'
$running = $null
for ($attempt = 0; $attempt -lt 5; ++$attempt) {{
    try {{
        $running = @(Get-CimInstance Win32_Process -Filter "Name = 'steam.exe' OR Name = 'steamwebhelper.exe'")
        break
    }} catch {{
        if ($attempt -eq 4) {{ throw ('CIM process query failed: ' + $_.Exception.Message) }}
        Start-Sleep -Seconds 1
    }}
}}
foreach ($process in $running) {{
    $owner = $null
    for ($attempt = 0; $attempt -lt 3; ++$attempt) {{
        try {{
            $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
            break
        }} catch {{
            if ($attempt -eq 2) {{
                throw ('Steam owner query failed for PID ' + $process.ProcessId + ': ' + $_.Exception.Message)
            }}
            Start-Sleep -Milliseconds 500
        }}
    }}
    if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne $principal.SID.Value) {{
        throw ('Unexpected Steam process owner for PID ' + $process.ProcessId + ' (rc=' + $owner.ReturnValue + ').')
    }}
}}
if ($running.Count) {{
    . '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
    $steam = Join-Path (Get-CustomerSteamRoot) 'steam.exe'
    $signature = Get-AuthenticodeSignature -LiteralPath $steam
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {{
        throw 'Expected the signed Steam client.'
    }}
    Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
    [CustomerConsole]::Run($principal.SID.Value, $steam, '-shutdown', 0) | Out-Null
    $until = [DateTime]::UtcNow.AddSeconds(35)
    while (Get-Process -Name steam,steamwebhelper -ErrorAction SilentlyContinue) {{
        if ([DateTime]::UtcNow -gt $until) {{
            $remaining = @(Get-CimInstance Win32_Process -Filter (
                "Name = 'steam.exe' OR Name = 'steamwebhelper.exe'"))
            foreach ($process in $remaining) {{
                $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
                if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne $principal.SID.Value) {{
                    throw ('Unexpected Steam process owner for PID ' + $process.ProcessId + '.')
                }}
                & taskkill.exe /F /T /PID $process.ProcessId 2>$null | Out-Null
            }}
            $forceUntil = [DateTime]::UtcNow.AddSeconds(10)
            while (Get-Process -Name steam,steamwebhelper -ErrorAction SilentlyContinue) {{
                if ([DateTime]::UtcNow -gt $forceUntil) {{
                    throw 'Steam did not exit after forced cleanup.'
                }}
                Start-Sleep -Milliseconds 250
            }}
            break
        }}
        Start-Sleep -Milliseconds 500
    }}
}}
$grant = 'C:\Program Files\CloudGaming\SaveSeats\{self.session}'
if ([IO.Directory]::Exists($grant)) {{
    [IO.File]::Delete((Join-Path $grant 'save-grant.txt'))
}}
'CUSTOMER_GUEST_CLOSED'
}} catch {{
    'CUSTOMER_CLEANUP_FAILED: ' + $_.Exception.Message
}}
""", boot_timeout=60, command_timeout=50)
        if result != "CUSTOMER_GUEST_CLOSED":
            raise RuntimeError(f"Windows did not finish customer cleanup ({result})")
        LOG.info(
            "GTA cleanup %s timings: sender=%.2fs game=%.2fs checkpoint=%.2fs steam-and-network=%.2fs",
            self.session, sender_stopped - started,
            game_closed - sender_stopped, checkpointed - game_closed,
            monotonic() - checkpointed,
        )


class _StandardCustomerLease:
    def __init__(self, host, session, account, username, setup, *, app_id):
        if app_id not in STANDARD_CATALOG_APP_IDS or setup:
            raise ValueError("Expected an installed standard catalog game lease")
        self.host = host
        self.session = session
        self.account = account
        self.username = username
        self.setup = setup
        self.app_id = app_id
        ice_port_range = getattr(host, "ice_port_range", None)
        if not isinstance(ice_port_range, tuple):
            ice_port_range = None
        self.sender = WindowsSender(host.runtime, username, host.egress, app_id=app_id,
                                    ice_port_range=ice_port_range)
        self.interactive = WindowsInteractiveSeat(
            username, lambda *_: self.sender.stop(),
            home=r"P:\Profile\Windows",
        )
        self.launch_attempted = False

    def prepare(self):
        started = monotonic()
        spec = self.host.games[self.app_id]
        self.sender.install_capture_scripts()
        scripts_ready = monotonic()
        self.sender.synchronize_clock()
        if not self.sender.configure():
            raise RuntimeError("The Windows login session did not configure its egress")
        mounted = False
        for attempt in range(3):
            try:
                mounted = self.sender.mount_standard_library(
                    spec["build"], spec["executable_sha256"])
                break
            except RuntimeError as error:
                # The Windows storage service can briefly reject a freshly
                # hot-added NVMe partition. The disk identity is revalidated
                # on every attempt, so retrying is safe.
                if "Not Supported" not in str(error) or attempt == 2:
                    raise
                LOG.warning("Catalog library storage was not ready; retrying")
                sleep(2)
        if not mounted:
            raise RuntimeError("The standard catalog library did not mount")
        library_ready = monotonic()
        if self.app_id in (271590, 3240220):
            # The Rockstar SDK depot refresh ships a newer Launcher/Social Club
            # than the qualified build installed on C:. Point Steam's
            # RunningInstallScript back at the installed HasRunKey versions so
            # the first customer launch does not try to reinstall Social Club.
            self.sender.revert_gta_sdk_manifest()
        self.sender.ensure_steam_client_service()
        result = self.interactive.start_steam(self.host.runtime)
        LOG.info(
            "Standard game lease %s timings: capture-scripts=%.2fs library=%.2fs steam=%.2fs",
            self.session, scripts_ready - started, library_ready - scripts_ready,
            monotonic() - library_ready)
        return result

    def launch_game(self):
        self.launch_attempted = True
        result = self.sender.launch_authenticated_game()
        if result not in ("CS2_LAUNCH_DISPATCHED", "STEAM_LAUNCH_DISPATCHED",
                          "ALREADY_LAUNCHING"):
            raise RuntimeError("Steam did not dispatch the catalog game launch")
        return True

    def cleanup(self):
        if not self.sender.stop():
            raise RuntimeError("The previous catalog sender is still active")
        if self.launch_attempted:
            game = self.sender.game
            result = self.sender.invoke(rf"""
$ErrorActionPreference = 'Stop'
$principal = Get-LocalUser -Name '{self.username}'
$game = '{game.executable_path}'
$targets = @(Get-CimInstance Win32_Process -Filter "Name='{game.process_name}.exe'")
foreach ($process in $targets) {{
    $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
    if ($process.SessionId -eq 0 -or $process.ExecutablePath -ne $game -or
            $owner.ReturnValue -ne 0 -or $owner.Sid -ne $principal.SID.Value) {{
        throw 'Unexpected catalog game process during cleanup.'
    }}
    Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
}}
$until = [DateTime]::UtcNow.AddSeconds(35)
while (@(Get-CimInstance Win32_Process -Filter "Name='{game.process_name}.exe'").Count) {{
    if ([DateTime]::UtcNow -gt $until) {{ throw 'Catalog game did not exit.' }}
    Start-Sleep -Milliseconds 500
}}
'CATALOG_GAME_CLOSED'
""", boot_timeout=60, command_timeout=50)
            if result != "CATALOG_GAME_CLOSED":
                raise RuntimeError(f"Windows did not close the catalog game ({result})")
        result = self.sender.invoke(rf"""
$ErrorActionPreference = 'Stop'
$principal = Get-LocalUser -Name '{self.username}'
$running = $null
for ($attempt = 0; $attempt -lt 5; ++$attempt) {{
    try {{
        $running = @(Get-CimInstance Win32_Process -Filter "Name = 'steam.exe' OR Name = 'steamwebhelper.exe'")
        break
    }} catch {{
        if ($attempt -eq 4) {{ throw ('CIM process query failed: ' + $_.Exception.Message) }}
        Start-Sleep -Seconds 1
    }}
}}
foreach ($process in $running) {{
    $owner = $null
    for ($attempt = 0; $attempt -lt 3; ++$attempt) {{
        try {{
            $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
            break
        }} catch {{
            if ($attempt -eq 2) {{
                throw ('Steam owner query failed for PID ' + $process.ProcessId + ': ' + $_.Exception.Message)
            }}
            Start-Sleep -Milliseconds 500
        }}
    }}
    if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne $principal.SID.Value) {{
        throw ('Unexpected Steam process owner for PID ' + $process.ProcessId + ' (rc=' + $owner.ReturnValue + ').')
    }}
}}
if ($running.Count) {{
    . '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
    $steam = Join-Path (Get-CustomerSteamRoot) 'steam.exe'
    $signature = Get-AuthenticodeSignature -LiteralPath $steam
    if ($signature.Status -ne 'Valid' -or
            $signature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {{
        throw 'Expected the signed Steam client.'
    }}
    Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
    [CustomerConsole]::Run($principal.SID.Value, $steam, '-shutdown', 0) | Out-Null
    $until = [DateTime]::UtcNow.AddSeconds(35)
    while (Get-Process -Name steam,steamwebhelper -ErrorAction SilentlyContinue) {{
        if ([DateTime]::UtcNow -gt $until) {{
            $remaining = @(Get-CimInstance Win32_Process -Filter (
                "Name = 'steam.exe' OR Name = 'steamwebhelper.exe'"))
            foreach ($process in $remaining) {{
                $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
                if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne $principal.SID.Value) {{
                    throw ('Unexpected Steam process owner for PID ' + $process.ProcessId + '.')
                }}
                & taskkill.exe /F /T /PID $process.ProcessId 2>$null | Out-Null
            }}
            $forceUntil = [DateTime]::UtcNow.AddSeconds(10)
            while (Get-Process -Name steam,steamwebhelper -ErrorAction SilentlyContinue) {{
                if ([DateTime]::UtcNow -gt $forceUntil) {{
                    throw 'Steam did not exit after forced cleanup.'
                }}
                Start-Sleep -Milliseconds 250
            }}
            break
        }}
        Start-Sleep -Milliseconds 500
    }}
}}
'CATALOG_CUSTOMER_GUEST_CLOSED'
""", command_timeout=50)
        if result != "CATALOG_CUSTOMER_GUEST_CLOSED":
            raise RuntimeError(f"Windows did not finish catalog cleanup ({result})")


# Backward-compatible import for tests and callers from the CS2-only release.
_CS2CustomerLease = _StandardCustomerLease


class _DeveloperLease:
    """No-launcher desktop lifecycle for the dedicated pcg-dev seat."""

    def __init__(self, host, session, username, lease):
        self.host = host
        self.session = session
        self.username = username
        self.lease = lease
        ice_port_range = getattr(host, "ice_port_range", None)
        if not isinstance(ice_port_range, tuple):
            ice_port_range = None
        self.sender = WindowsSender(
            host.runtime, username, host.egress, app_id=3240220,
            ice_port_range=ice_port_range, developer=True)

    def _verify_steam(self):
        result = self.sender.invoke(r"""
$ErrorActionPreference='Stop'
$steam = 'C:\Program Files (x86)\Steam\Steam.exe'
if (!(Test-Path -LiteralPath $steam -PathType Leaf)) {
    throw 'The machine-wide Steam client is not installed.'
}
$signature = Get-AuthenticodeSignature -LiteralPath $steam
if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {
    throw 'The machine-wide Steam client did not pass Valve signature verification.'
}
'DEVELOPER_STEAM_READY'
""", command_timeout=45)
        if result != "DEVELOPER_STEAM_READY":
            raise RuntimeError("The machine-wide Steam client is not verified")

    def _prepare_guest(self):
        self.sender.install_developer_scripts()
        self.sender.synchronize_clock()
        if not self.sender.configure():
            raise RuntimeError("The developer VM network did not configure")
        self._verify_steam()
        # Attach and assign G:/H:/I: to the developer NVMe libraries before
        # GTA prerequisites inspect G:. Drive letters are not persisted in a
        # freshly recreated Windows system overlay.
        script = SCRIPTS / "Prepare-DeveloperLibraries.ps1"
        with ready_agent(self.host.runtime.sockets / "agent.sock", timeout=45) as send:
            output = powershell(send, [
                "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                "-File", str(script), "-SeatUser", self.username,
            ], timeout=240)
        try:
            libraries = json.loads(output)
        except json.JSONDecodeError as error:
            raise RuntimeError(
                f"Developer library preparation returned invalid data: {output[-500:]}"
            ) from error
        for key in ("gta", "games", "cs2", "steam"):
            if key not in libraries:
                raise RuntimeError(f"Developer library preparation omitted {key}")
        if not libraries["gta"].get("exists") or not libraries["games"].get("exists") or \
                not libraries["cs2"].get("exists"):
            raise RuntimeError("One or more developer Steam libraries are unavailable")
        with ready_agent(self.host.runtime.sockets / "agent.sock", timeout=30) as send:
            WindowsSaveQga._write(
                send, r"C:\ProgramData\CloudGamingV2\developer-ready.json",
                json.dumps(libraries, separators=(",", ":")).encode("ascii"))
        if not getattr(self.host.runtime, "gta_prerequisites_ready", False):
            self.sender.prepare_gta_prerequisites()
            self.host.runtime.gta_prerequisites_ready = True
        return True

    def prepare(self):
        started = monotonic()
        result = self._prepare_guest()
        LOG.info("Developer desktop preparation completed in %.2fs",
                 monotonic() - started)
        return result

    def cleanup(self):
        return self.sender.stop()

    def reboot(self):
        runtime = self.host.runtime
        agent = runtime.sockets / "agent.sock"
        with ready_agent(agent, timeout=45) as send:
            boot_before = powershell(send, [
                "-NoProfile", "-NonInteractive", "-Command",
                "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToFileTimeUtc()",
            ], timeout=30).strip()
            armed = powershell(send, [
                "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                "-File", str(SCRIPTS / "Enable-QAPilotAutologon.ps1"),
                "-SeatUser", self.username,
                "-AllowDeveloperAdministrator",
                "-UseStoredSeatPassword",
            ], timeout=60)
            if armed != "CUSTOMER_AUTOLOGON_CONFIGURED":
                raise RuntimeError("Windows did not arm the developer console for reboot")
            send("guest-exec", {
                "path": r"C:\Windows\System32\shutdown.exe",
                "arg": ["/r", "/f", "/t", "0"],
                "capture-output": False,
            })
        deadline = monotonic() + 360
        last = ""
        while monotonic() < deadline:
            sleep(2)
            probe = ""
            prepare_error = None
            status = None
            try:
                with ready_agent(agent, timeout=8) as send:
                    probe = powershell(send, [
                        "-NoProfile", "-NonInteractive", "-Command", rf"""
$ErrorActionPreference='Stop'
if (!('CustomerConsole' -as [type])) {{
    Add-Type -Path '{SCRIPTS / 'CustomerConsole.cs'}'
}}
$seat = Get-LocalUser -Name '{self.username}'
[pscustomobject]@{{
    boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToFileTimeUtc()
    owned = [CustomerConsole]::IsDeveloperOwnedBy($seat.SID.Value)
}} | ConvertTo-Json -Compress
"""], timeout=30)
                # Close the probe's single-client QGA connection before
                # preparation opens its own QGA sessions.
                status = json.loads(probe)
                last = probe
            except (OSError, RuntimeError, TimeoutError, ValueError) as error:
                prepare_error = error
            if (prepare_error is None and status is not None
                    and str(status.get("boot")) != boot_before
                    and status.get("owned") is True):
                # Let QEMU's virtio-serial chardev observe the probe socket
                # close before the preparation session opens a fresh client.
                sleep(0.2)
                try:
                    self._prepare_guest()
                except (OSError, RuntimeError, TimeoutError, ValueError) as error:
                    prepare_error = error
                else:
                    return True
            if prepare_error is not None:
                last = f"{probe}; {type(prepare_error).__name__}: {prepare_error}"
            elif probe:
                last = probe
            if prepare_error is not None:
                LOG.warning("Developer Windows reboot is not ready yet: %s", last)
                continue
        raise TimeoutError(f"Developer Windows reboot did not return its desktop ({last})")
