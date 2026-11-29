"""Measure the interactive QA display without changing its mode."""
import argparse
from base64 import b64encode
from contextlib import closing
import json
from pathlib import Path
from runpy import run_path
import re

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = r"C:\ProgramData\CloudGamingV2-Pattern\QA-RefreshProbe.ps1"
COMMAND = rf"""
$ErrorActionPreference = 'Stop'
$name = 'QA-RefreshProbe'
$path = '\CloudGamingV2\'
$script = '{SCRIPT}'
$result = 'C:\Users\pcgqa\AppData\Local\Temp\pcg-refresh-probe.json'
$identity = (Get-CimInstance Win32_ComputerSystem).UserName
if ($identity -notmatch '\\pcgqa$' -or
    (Get-ScheduledTask -TaskName $name -TaskPath $path -ErrorAction SilentlyContinue)) {{
    throw 'Expected isolated QA console without an existing refresh probe'
}}
if (Test-Path -LiteralPath $result) {{ throw 'An existing refresh receipt must be retired first' }}
$argument = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + $script + '"'
$action = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument $argument
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::FromSeconds(20))
Register-ScheduledTask -TaskName $name -TaskPath $path -Action $action -Principal $principal -Settings $settings | Out-Null
try {{
    Start-ScheduledTask -TaskName $name -TaskPath $path
    for ($i = 0; $i -lt 27; $i++) {{
        if (Test-Path -LiteralPath $result) {{ Get-Content -Raw -LiteralPath $result; return }}
        Start-Sleep -Milliseconds 700
    }}
    throw "QA display probe failed ($((Get-ScheduledTaskInfo -TaskName $name -TaskPath $path).LastTaskResult))"
}} finally {{
    $owned = Get-ScheduledTask -TaskName $name -TaskPath $path
    if ($owned.Actions.Arguments -eq $argument) {{
        if ($owned.State -eq 'Running') {{ Stop-ScheduledTask -InputObject $owned }}
        Unregister-ScheduledTask -InputObject $owned -Confirm:$false
    }}
    Remove-Item -LiteralPath $result -ErrorAction SilentlyContinue
}}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--display", help="Explicit Windows display name in a multi-output QA test")
    display = parser.parse_args().display
    if display and not re.fullmatch(r"DISPLAY[0-9]{1,3}", display):
        parser.error("Expected DISPLAY followed by one to three digits")
    command = COMMAND
    if display:
        command = COMMAND.replace("+ $script + '\"'", f"+ $script + '\" -DisplayName {display}'")
    guest = run_path(str(ROOT / "scripts/windows-seat-probe.py"))
    with closing(guest["channel"]()) as channel:
        io = next(channel)

        def powershell(command):
            code, output = guest["run"](io, guest["POWERSHELL"], "-NoProfile", "-NonInteractive",
                                        "-Command", command, timeout=30, capture_errors=True)
            if code:
                raise RuntimeError(output)
            return output

        powershell(f"if (Test-Path -LiteralPath '{SCRIPT}') {{ throw 'Existing QA probe script' }}")
        payload = (ROOT / "guest/windows/Measure-QASunshineRefresh.ps1").read_bytes()
        call = guest["call"]
        fd = call(io, "guest-file-open", {"path": SCRIPT, "mode": "wb"})
        try:
            call(io, "guest-file-write", {"handle": fd, "buf-b64": b64encode(payload).decode()})
        finally:
            call(io, "guest-file-close", {"handle": fd})
        try:
            output = powershell(command).strip()
            receipt = json.loads(output)
            if "error" in receipt:
                raise RuntimeError(receipt["error"])
            print(output)
        finally:
            powershell(f"Remove-Item -LiteralPath '{SCRIPT}' -ErrorAction SilentlyContinue")


if __name__ == "__main__":
    main()
