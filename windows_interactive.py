"""Start and stop GTA in the dedicated limited Windows interactive session."""
from base64 import b64decode
from contextlib import suppress
import re
from pathlib import PureWindowsPath
from time import monotonic, sleep
from uuid import uuid4

from windows_save_qga import POWERSHELL, powershell, ready_agent
from windows_worker import WindowsGameCloseTimeout

TASK_DIRECTORY = "\\CloudGaming\\Customer\\"
PROFILE_SUFFIX = PureWindowsPath(r"Documents\Rockstar Games\GTAV Enhanced\Profiles")
SCRIPTS = PureWindowsPath(r"C:\Program Files\CloudGaming\Customer")
GAME = PureWindowsPath(r"G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe")


def launch_receipt(send, command, *, timeout=55, defer_read=False, capture_output=False):
    # Steam can keep the QGA output pipe open after the System launcher exits.
    # Dispatch without captured handles and read a receipt from the protected
    # installation directory through a separate guest-agent execution.
    receipt = SCRIPTS / f"launch-{uuid4().hex}.receipt"
    wrapper = f"""
$ErrorActionPreference = 'Stop'
try {{
    $result = & {{
{command}
    }}
    [IO.File]::WriteAllText('{receipt}', "OK`n" + [string]$result)
}} catch {{
    [IO.File]::WriteAllText('{receipt}', "ERROR`n" + $_.Exception.ToString())
    exit 1
}}
"""
    process = send("guest-exec", {
        "path": POWERSHELL,
        "arg": ["-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                "RemoteSigned", "-Command", wrapper],
        "capture-output": capture_output,
    })
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if defer_read:
            try:
                handle = send("guest-file-open", {"path": str(receipt), "mode": "rb"})
            except RuntimeError:
                handle = None
            if handle is not None:
                try:
                    record = send("guest-file-read", {"handle": handle, "count": 4096})
                finally:
                    with suppress(Exception):
                        send("guest-file-close", {"handle": handle})
                value = b64decode(
                    record.get("buf-b64", ""), validate=True
                ).decode("utf-8", "replace")
                if value.startswith("ERROR\n"):
                    raise RuntimeError(
                        f"Unexpected Windows launch receipt: {value[:1000]}")
                if value.startswith("OK\n"):
                    return receipt
            sleep(0.25)
            continue
        status = send("guest-exec-status", {"pid": process["pid"]})
        if status.get("exited"):
            if status.get("exitcode") != 0:
                try:
                    detail = powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
                        f"[IO.File]::ReadAllText('{receipt}')"], timeout=10)
                except (OSError, RuntimeError, TimeoutError):
                    detail = ""
                if not detail and capture_output:
                    detail = (
                        b64decode(status.get("err-data", ""), validate=True)
                        .decode("utf-8", "replace")
                        + b64decode(status.get("out-data", ""), validate=True)
                        .decode("utf-8", "replace")
                    ).strip()
                raise RuntimeError(
                    "The Windows launch controller did not complete" +
                    (f": {detail[:1000]}" if detail else "")
                )
            if defer_read:
                return receipt
            value = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", f"""
$ErrorActionPreference = 'Stop'
$value = [IO.File]::ReadAllText('{receipt}')
[IO.File]::Delete('{receipt}')
$value
"""])
            if not value.startswith("OK\n"):
                raise RuntimeError(f"Unexpected Windows launch receipt: {value[:1000]}")
            return value.removeprefix("OK\n")
        sleep(0.25)
    raise TimeoutError("The Windows launch controller did not exit")


def read_launch_receipt(read_agent, receipt):
    # The sender is already running. A retry only reads the same receipt.
    for attempt in range(3):
        try:
            with read_agent() as reader:
                handle = reader("guest-file-open", {"path": str(receipt), "mode": "rb"})
                try:
                    record = reader("guest-file-read", {"handle": handle, "count": 1024})
                finally:
                    with suppress(OSError):
                        reader("guest-file-close", {"handle": handle})
            if record["count"] >= 1024:
                raise RuntimeError("The Windows launch receipt exceeded its size limit")
            value = b64decode(record.get("buf-b64", ""), validate=True).decode("utf-8").strip()
            if value.startswith("ERROR\n"):
                raise RuntimeError(f"Unexpected Windows launch receipt: {value[:1000]}")
            # Receipts written by the previous release contain the raw result
            # only. Keep reading one safely across an in-place worker upgrade.
            return value.removeprefix("OK\n")
        except OSError:
            if attempt == 2:
                raise
            sleep(0.5)


class WindowsInteractiveSeat:
    def __init__(self, username, revoke_media, *, home=None):
        if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", username) or not callable(revoke_media):
            raise ValueError("A dedicated Windows seat account and media revocation are required")
        self.username = username
        self.revoke_media = revoke_media
        self.home = (PureWindowsPath(home) if home is not None
                     else PureWindowsPath(r"C:\Users") / username)

    def profiles(self, session, token):
        return str(self.home / PROFILE_SUFFIX)

    def _invoke(self, operation, runtime, *, force_close=False):
        if operation not in {"Start", "Stop"}:
            raise ValueError("Unknown Windows game operation")
        script = SCRIPTS / "Control-CustomerGta.ps1"
        expected_args = f'-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "{script}" -Operation {operation}'
        dispatch_args = expected_args + " -ForceClose" if force_close else expected_args
        target_running = "$true" if operation == "Start" else "$false"
        launch_pid, launch_started = getattr(runtime, "windows_launcher_process", (0, 0))
        command = f"""
$ErrorActionPreference = 'Stop'
$principal = Get-LocalUser -Name '{self.username}'
if (!$principal.Enabled) {{ throw 'Windows seat account is disabled.' }}
$admins = Get-LocalGroupMember -SID 'S-1-5-32-544'
if ($principal.SID -in @($admins.SID)) {{ throw 'Windows seat account must be limited.' }}
$profile = Get-CimInstance Win32_UserProfile | Where-Object {{ $_.SID -eq $principal.SID.Value }}
if (!$profile -or $profile.LocalPath -ne '{self.home}') {{ throw 'Dedicated Windows seat profile is missing.' }}
$task = Get-ScheduledTask -TaskPath '{TASK_DIRECTORY}' -TaskName '{operation}Gta'
$who = $task.Principal.UserId
$taskSid = if ($who -match '^S-1-') {{ $who }} else {{
    [Security.Principal.NTAccount]::new($who).Translate([Security.Principal.SecurityIdentifier]).Value
}}
if (!$task.Settings.Enabled -or $taskSid -ne $principal.SID.Value -or
    $task.Principal.LogonType -ne 'Interactive' -or $task.Principal.RunLevel -ne 'Limited' -or
    @($task.Actions).Count -ne 1 -or $task.Actions[0].Execute -ne '{POWERSHELL}' -or
    $task.Actions[0].Arguments -cne '{expected_args}') {{
    throw 'Unexpected Windows interactive GTA task.'
}}
for ($path = '{script}'; $path; $path = [IO.Path]::GetDirectoryName($path)) {{
    $item = Get-Item -LiteralPath $path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {{ throw 'Unexpected GTA task path.' }}
}}
function Test-Gta {{
    $games = @(Get-CimInstance Win32_Process -Filter "Name = 'GTA5_Enhanced.exe'")
    if (!$games.Count) {{ return $false }}
    if ($games.Count -ne 1 -or $games[0].SessionId -eq 0 -or $games[0].ExecutablePath -ne '{GAME}') {{
        throw 'Unexpected running GTA process.'
    }}
    $owner = Invoke-CimMethod -InputObject $games[0] -MethodName GetOwnerSid
    if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne $principal.SID.Value) {{
        throw 'GTA process belongs to another Windows user.'
    }}
    return $true
}}
if ('{operation}' -eq 'Stop' -and {launch_pid}) {{
    $launch = Get-Process -Id {launch_pid} -ErrorAction SilentlyContinue
    if ($launch -and $launch.StartTime.ToFileTimeUtc() -eq {launch_started}) {{
        $details = Get-CimInstance Win32_Process -Filter 'ProcessId = {launch_pid}'
        $owner = Invoke-CimMethod -InputObject $details -MethodName GetOwnerSid
        if ($owner.ReturnValue -or $owner.Sid -ne $principal.SID.Value -or $details.ExecutablePath -ne '{POWERSHELL}') {{
            throw 'Windows launch wrapper ownership changed.'
        }}
        Stop-Process -InputObject $launch -Force
    }}
}}
if ((Test-Gta) -ne {target_running}) {{
    Add-Type -Path '{SCRIPTS}\\CustomerConsole.cs'
    if ('{operation}' -eq 'Start') {{
        $launch = [CustomerConsole]::Run($principal.SID.Value, '{POWERSHELL}', '{expected_args}', 0)
        $process = Get-Process -Id $launch -ErrorAction Stop
        "GTA_START_DISPATCHED:$launch" + ':' + $process.StartTime.ToFileTimeUtc()
        return
    }}
    $exit = [CustomerConsole]::Run($principal.SID.Value, '{POWERSHELL}', '{dispatch_args}', 45000)
    if ($exit -eq 42) {{ 'GTA_CLOSE_TIMEOUT'; return }}
    if ($exit) {{ throw 'GTA did not complete the approved closure.' }}
    for ($i = 0; $i -lt 40 -and (Test-Gta) -ne {target_running}; ++$i) {{
        Start-Sleep -Seconds 1
    }}
}}
if ((Test-Gta) -ne {target_running}) {{ throw 'Windows GTA did not enter the expected state.' }}
'GTA_{operation.upper()}_VERIFIED'
"""
        with ready_agent(runtime.sockets / "agent.sock") as send:
            if operation == "Start":
                receipt = launch_receipt(send, command)
            else:
                receipt = powershell(send, ["-NoProfile", "-NonInteractive", "-Command", command], timeout=75)
        dispatched = re.fullmatch(r"GTA_START_DISPATCHED:([0-9]{1,10}):([0-9]{1,20})", receipt)
        if operation == "Start" and dispatched:
            runtime.windows_launcher_process = tuple(map(int, dispatched.groups()))
            return True
        if operation == "Stop" and receipt == "GTA_CLOSE_TIMEOUT":
            raise WindowsGameCloseTimeout("GTA did not close its verified game window")
        return receipt == f"GTA_{operation.upper()}_VERIFIED"

    def start(self, session, token, runtime):
        return self._invoke("Start", runtime)

    def start_steam(self, runtime, *, app_id=None):
        if app_id is not None and (type(app_id) is not int or app_id < 1):
            raise ValueError("Expected a catalog Steam AppID")
        launch_arguments = '-cef-force-accessibility'
        if app_id is not None:
            launch_arguments += f' -applaunch {app_id}'
        with ready_agent(runtime.sockets / "agent.sock") as send:
            return launch_receipt(send, rf"""
$principal = Get-LocalUser -Name '{self.username}'
. '{SCRIPTS}\Get-CustomerSteamRoot.ps1'
$steam = Get-Item -LiteralPath (Join-Path (Get-CustomerSteamRoot) 'steam.exe')
$signature = Get-AuthenticodeSignature -LiteralPath $steam.FullName
if (($steam.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    $signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {{
    throw 'Expected the official Steam client.'
}}
Add-Type -Path '{SCRIPTS}\CustomerConsole.cs'
[CustomerConsole]::Run($principal.SID.Value, $steam.FullName, '{launch_arguments}', 0) | Out-Null
'STEAM_SETUP_DISPATCHED'
""") == "STEAM_SETUP_DISPATCHED"

    def revoke(self, session, token, runtime):
        return self.revoke_media(session, token, runtime) is True

    def stop(self, session, token, runtime, *, force_close=False):
        return self._invoke("Stop", runtime, force_close=force_close)
