"""Start and stop GTA in the dedicated limited Windows interactive session."""
import re
from pathlib import PureWindowsPath

from staging_ubuntu import guest_command
from windows_save_qga import POWERSHELL

TASK_DIRECTORY = "\\CloudGaming\\Customer\\"
PROFILE_SUFFIX = PureWindowsPath(r"Documents\Rockstar Games\GTAV Enhanced\Profiles")
SCRIPTS = PureWindowsPath(r"C:\Program Files\CloudGaming\Customer")
GAME = PureWindowsPath(r"G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe")


class WindowsInteractiveSeat:
    def __init__(self, username, revoke_media):
        if not re.fullmatch(r"pcg-[a-z0-9]{1,16}", username) or not callable(revoke_media):
            raise ValueError("A dedicated Windows seat account and media revocation are required")
        self.username = username
        self.revoke_media = revoke_media
        self.home = PureWindowsPath(r"C:\Users") / username

    def profiles(self, session, token):
        return str(self.home / PROFILE_SUFFIX)

    def _invoke(self, operation, runtime):
        if operation not in {"Start", "Stop"}:
            raise ValueError("Unknown Windows game operation")
        script = SCRIPTS / "Control-CustomerGta.ps1"
        expected_args = f'-NoProfile -NonInteractive -File "{script}" -Operation {operation}'
        target_running = "$true" if operation == "Start" else "$false"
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
if ((Test-Gta) -ne {target_running}) {{
    if ($task.State -ne 'Running') {{ Start-ScheduledTask -InputObject $task }}
    for ($i = 0; $i -lt 40 -and (Test-Gta) -ne {target_running}; ++$i) {{
        Start-Sleep -Seconds 1
    }}
}}
if ((Test-Gta) -ne {target_running}) {{ throw 'Windows GTA did not enter the expected state.' }}
'GTA_{operation.upper()}_VERIFIED'
"""
        return guest_command(runtime, POWERSHELL, ["-NoProfile", "-NonInteractive", "-Command", command],
                             timeout=55) == f"GTA_{operation.upper()}_VERIFIED"

    def start(self, session, token, runtime):
        return self._invoke("Start", runtime)

    def revoke(self, session, token, runtime):
        return self.revoke_media(session, token, runtime) is True

    def stop(self, session, token, runtime):
        return self._invoke("Stop", runtime)
