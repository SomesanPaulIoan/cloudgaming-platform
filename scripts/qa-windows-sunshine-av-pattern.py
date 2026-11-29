"""Schedule the standalone A/V marker on the isolated Windows Sunshine QA console."""
import argparse
from base64 import b64encode
from contextlib import closing
from pathlib import Path
from runpy import run_path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = r"C:\ProgramData\CloudGamingV2-Pattern\QA-SunshineAvPattern.ps1"
SOURCE = r"C:\ProgramData\CloudGamingV2-Pattern\QA-SunshineAvSource.cs"
RECEIPT = r"C:\Users\pcgqa\AppData\Local\Temp\cloudgaming-sunshine-av-source.json"
TASK = "QA-SunshineAvPattern"
PREFIX = rf"""
$ErrorActionPreference = 'Stop'
$script = '{SCRIPT}'
$source = '{SOURCE}'
$receipt = '{RECEIPT}'
$name = '{TASK}'
$taskPath = '\CloudGamingV2\'
"""
START = r"""
$fixture = Get-ScheduledTask -TaskName 'QA-DirectAuditSunshine' -TaskPath $taskPath
if ($fixture.State -ne 'Running') { throw 'The isolated direct Sunshine fixture is not running' }
$identity = (Get-CimInstance Win32_ComputerSystem).UserName
if ($identity -notmatch '\\pcgqa$') { throw 'The interactive QA account is required' }
$argument = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + $script + '"'
$action = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument $argument
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::FromSeconds(45))
Register-ScheduledTask -TaskName $name -TaskPath $taskPath -Action $action -Principal $principal -Settings $settings | Out-Null
Start-ScheduledTask -TaskName $name -TaskPath $taskPath
"""
CLEANUP = r"""
$task = Get-ScheduledTask -TaskName $name -TaskPath $taskPath -ErrorAction SilentlyContinue
if ($task) {
    if ($task.State -eq 'Running') { Stop-ScheduledTask -InputObject $task }
    Unregister-ScheduledTask -InputObject $task -Confirm:$false
}
foreach ($artifact in @($script, $source, $receipt)) {
    if (Test-Path -LiteralPath $artifact) { Remove-Item -LiteralPath $artifact }
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("start", "receipt", "cleanup"))
    args = parser.parse_args()
    guest = run_path(str(ROOT / "scripts/windows-seat-probe.py"))
    with closing(guest["channel"]()) as channel:
        io = next(channel)

        def powershell(code):
            status, output = guest["run"](io, guest["POWERSHELL"], "-NoProfile", "-NonInteractive",
                                          "-Command", PREFIX + code, timeout=20, capture_errors=True)
            if status:
                raise RuntimeError(output)
            return output

        if args.operation == "cleanup":
            powershell(CLEANUP)
            return
        if args.operation == "receipt":
            print(guest["read_guest_file"](io, RECEIPT, max_chunks=4, chunk_size=4096))
            return
        powershell(r"""
$fixture = Get-ScheduledTask -TaskName 'QA-DirectAuditSunshine' -TaskPath $taskPath
if ($fixture.State -ne 'Running' -or (Test-Path -LiteralPath $script) -or
    (Test-Path -LiteralPath $source) -or (Test-Path -LiteralPath $receipt)) {
    throw 'The isolated direct fixture must be running and the marker must be absent'
}
""")
        call = guest["call"]
        try:
            for destination, filename in ((SCRIPT, "Show-QASunshineAvPattern.ps1"),
                                          (SOURCE, "QASunshineAvSource.cs")):
                payload = (ROOT / "guest/windows" / filename).read_bytes()
                handle = call(io, "guest-file-open", {"path": destination, "mode": "wb"})
                try:
                    call(io, "guest-file-write", {"handle": handle, "buf-b64": b64encode(payload).decode()})
                finally:
                    call(io, "guest-file-close", {"handle": handle})
            powershell(START)
        except Exception:
            powershell(CLEANUP)
            raise


if __name__ == "__main__":
    main()
