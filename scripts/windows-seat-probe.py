"""Check the single Windows QA guest over its private QEMU agent channel."""
import argparse
import base64
import json
from pathlib import Path
import re
import socket
import time

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "runtime/windows-installer"
GPU = "GPU-1ec8e934-9f53-ad06-d20c-20b151963b46"
DEVICE = WORKSPACE / "guest-agent.sock"
POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
CSCRIPT = r"C:\Windows\System32\cscript.exe"
SLMGR = r"C:\Windows\System32\slmgr.vbs"


def channel():
    if WORKSPACE.stat().st_mode & 0o077 or not DEVICE.is_socket():
        raise RuntimeError("Expected the private Windows QA agent socket")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(4)
        client.connect(str(DEVICE))
        with client.makefile("rwb", buffering=0) as stream:
            snapshot = time.monotonic_ns() % (2**53)
            stream.write(b"\xff" + json.dumps({
                "execute": "guest-sync-delimited", "arguments": {"id": snapshot},
            }).encode() + b"\n")
            for response in stream:
                if response.startswith(b"\xff") and json.loads(response[1:]).get("return") == snapshot:
                    client.settimeout(12)
                    yield stream
                    return
    raise RuntimeError("Unable to synchronize with Windows QEMU agent")


def call(stream, operation, args=None):
    stream.write(json.dumps({"execute":operation,"arguments":args or {}}).encode()+b"\n")
    result = json.loads(stream.readline())
    if "return" not in result:
        raise RuntimeError(f"Windows guest agent rejected {operation}")
    return result["return"]


def run(stream, path, *args, timeout=60, capture_errors=False):
    pid = call(stream,"guest-exec",{"path":path,"arg":args,"capture-output":True})["pid"]
    for _ in range(timeout):
        record = call(stream,"guest-exec-status",{"pid":pid})
        if record.get("exited"):
            result = base64.b64decode(record.get("out-data","")).decode("utf-8",errors="replace")
            if capture_errors and record.get("exitcode"):
                result += base64.b64decode(record.get("err-data", "")).decode("utf-8", errors="replace")
            return record.get("exitcode"), result.strip()
        time.sleep(1)
    raise TimeoutError(f"Windows guest probe exceeded {timeout} seconds")


def upload_payload(stream, file):
    path = fr"C:\ProgramData\CloudGamingV2\{file}"
    payload = (ROOT / "guest/windows" / file).read_bytes()
    fd = call(stream, "guest-file-open", {"path": path, "mode": "wb"})
    try:
        result = call(stream, "guest-file-write",
                      {"handle": fd, "buf-b64": base64.b64encode(payload).decode("ascii")})
        if result["count"] != len(payload):
            raise OSError("Incomplete Windows QA payload write")
    finally:
        call(stream, "guest-file-close", {"handle": fd})
    return path


def run_payload(stream, file, *args, timeout=60, capture_errors=False):
    path = upload_payload(stream, file)
    return run(stream, POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
               "RemoteSigned", "-File", path, *args, timeout=timeout, capture_errors=capture_errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "activate", "network", "gpu", "nvenc", "pearl", "cycle", "sync-clock", "webrtc", "wgc", "gta", "gta-default", "d3d", "d3d-dxgi", "graphics", "gta-display", "gta-local", "gta-launch", "gta-running", "gta-stop", "gta-media-stop", "gta-prepare", "gta-display-restore", "steam-signin", "idle", "quiesce", "game-disk", "library"))
    parser.add_argument("--ticket", type=Path)
    parser.add_argument("--pilot-input", action="store_true")
    parser.add_argument("--pilot-stun", action="store_true")
    args = parser.parse_args()
    if (args.action in {"webrtc", "wgc", "gta", "gta-default", "d3d", "gta-media-stop"}) != bool(args.ticket):
        parser.error("A private QA ticket is required for WebRTC probes")
    if args.pilot_stun and not args.pilot_input:
        parser.error("Pilot STUN is only available for the private player")
    if args.pilot_input and args.action != "gta":
        parser.error("Pilot input is only available with the GTA sender")
    stream = channel()
    try:
        io = next(stream)
        if args.action == "gta-media-stop":
            ticket = args.ticket.read_text().strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{32}", ticket):
                raise ValueError("Invalid QA media capability")
            command = r"""
$ErrorActionPreference='Stop'
$task = Get-ScheduledTask -TaskPath '\CloudGamingV2\' -TaskName 'WebRTC-Window-QA' -ErrorAction SilentlyContinue
if (!$task) { exit 0 }
if ($task.Actions.Arguments -notmatch '(Test-QAWebRtc|Start-QAPilotMedia)\.ps1' -or
    $task.Actions.Arguments -notlike '*__TICKET__/whip*') { throw 'Another task owns the pilot sender.' }
Stop-ScheduledTask -InputObject $task -ErrorAction Stop
Unregister-ScheduledTask -InputObject $task -Confirm:$false
""".replace("__TICKET__", ticket)
            code, _ = run(io, POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                          command, timeout=35, capture_errors=True)
            if code:
                raise RuntimeError("Pilot sender cleanup could not be confirmed.")
            return
        if args.action == "gta-running":
            helper = upload_payload(io, "Get-QAGameImage.ps1")
            command = rf"""
$ErrorActionPreference='Stop'
. '{helper}'
$expected='G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
$identity=(Get-CimInstance Win32_ComputerSystem).UserName
if ($identity -notmatch '\\pcgqa$') {{ throw 'The pilot console is not signed in.' }}
$processes=@(Get-Process GTA5_Enhanced -ErrorAction SilentlyContinue)
if (!$processes.Count) {{ 'GTA_STOPPED'; exit 0 }}
if ($processes.Count -ne 1 -or [QAGameImage]::Path($processes[0].Id) -ne $expected) {{
    throw 'Unexpected GTA process.'
}}
$owner = Invoke-CimMethod -InputObject (Get-CimInstance Win32_Process -Filter "ProcessId=$($processes[0].Id)") -MethodName GetOwner
if ($owner.User -ne 'pcgqa') {{ throw 'GTA is not running as the pilot user.' }}
'GTA_RUNNING'
"""
            code, output = run(io, POWERSHELL, "-NoProfile", "-NonInteractive",
                               "-ExecutionPolicy", "RemoteSigned", "-Command", command, timeout=30, capture_errors=True)
            if code or output not in {"GTA_RUNNING", "GTA_STOPPED"}:
                raise RuntimeError("The GTA pilot process could not be verified: " + (output.splitlines() or ["missing status"])[0][:160])
            print(output)
            return
        if args.action == "gta-display-restore":
            code, output = run_payload(io, "Restore-QANvidiaDisplay.ps1", timeout=45, capture_errors=True)
            if code:
                raise RuntimeError(output)
            print(output)
            return
        if args.action in {"gta-prepare", "gta-launch"}:
            code, output = run_payload(io, "Prepare-QANvidiaDisplay.ps1", timeout=100, capture_errors=True)
            if code:
                raise RuntimeError(output)
            if args.action == "gta-prepare":
                print(output)
                return
        if args.action in {"webrtc", "wgc", "gta", "gta-default", "d3d", "d3d-dxgi", "graphics", "gta-display", "gta-local", "gta-launch", "gta-stop", "steam-signin"}:
            ticket = args.ticket.read_text().strip() if args.ticket else "0" * 32
            if not re.fullmatch(r"[A-Za-z0-9_-]{32}", ticket):
                raise ValueError("Invalid QA media capability")
            endpoint = "http://10.0.2.2:18751/" + ticket + "/whip"
            if args.action == "webrtc":
                code, output = run_payload(io, "Test-QAWebRtc.ps1", "-Endpoint", endpoint,
                                           timeout=110, capture_errors=True)
            else:
                upload_payload(io, "Test-QAWebRtc.ps1")
                fixture = {"gta-stop": "Stop-QAPilotGame.ps1", "gta-launch": "Start-QAGame.ps1", "gta-local": "Measure-QAGtaCapture.ps1", "gta-display": "Place-QAGtaWindow.ps1", "gta": "Test-QAWebRtc.ps1", "gta-default": "Test-QAWebRtc.ps1", "graphics": "Test-QAGraphics.ps1", "steam-signin": "Test-QASteamSignIn.ps1",
                           "d3d": "Show-QADirect3D.ps1",
                           "d3d-dxgi": "Show-QADirect3D.ps1"}.get(args.action, "Show-QAWebRtcPattern.ps1")
                helper = ""
                if args.pilot_input:
                    fixture = "Start-QAPilotMedia.ps1"
                    upload_payload(io, "Run-QAPilotInput.ps1")
                    helper = ",'Run-QAPilotInput.ps1'"
                upload_payload(io, fixture)
                if args.action in {"gta", "gta-default", "gta-local", "gta-launch", "gta-stop"}:
                    upload_payload(io, "Get-QAGameImage.ps1")
                    helper += ",'Get-QAGameImage.ps1'"
                if args.action in {"gta", "gta-default", "gta-launch"}:
                    upload_payload(io, "Test-QAGraphics.ps1")
                    helper += ",'Test-QAGraphics.ps1'"
                command = r'''
$ErrorActionPreference='Stop'
$identity = (Get-CimInstance Win32_ComputerSystem).UserName
if ($identity -notmatch '\\pcgqa$') { throw 'The guest must be signed in as the local QA operator.' }
$path = '\CloudGamingV2\'
$name = 'WebRTC-Window-QA'
if (Get-ScheduledTask -TaskPath $path -TaskName $name -ErrorAction SilentlyContinue) {
    throw 'The prior interactive probe has not been cleaned up.'
}
$source = Join-Path $env:ProgramData 'CloudGamingV2'
$dir = Join-Path $env:ProgramData 'CloudGamingV2-Pattern'
if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
if ((Get-Item -LiteralPath $dir).Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'Unexpected QA pattern directory.'
}
$sid = [Security.Principal.NTAccount]::new($identity).Translate([Security.Principal.SecurityIdentifier]).Value
& icacls.exe $dir '/inheritance:r' '/grant:r' '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "*${sid}:(OI)(CI)RX" | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'QA pattern ACL were not applied.' }
foreach ($file in (@('__FIXTURE__','Test-QAWebRtc.ps1'__HELPER__) | Select-Object -Unique)) {
    Copy-Item -LiteralPath (Join-Path $source $file) -Destination (Join-Path $dir $file) -Force
}
$agent = Join-Path $dir '__FIXTURE__'
$cmd = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + $agent + '"__ARGS__'
$action = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument $cmd
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$isGameLaunch = $agent.EndsWith('Start-QAGame.ps1')
$isPilot = $agent.EndsWith('Start-QAPilotMedia.ps1')
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::FromMinutes($(if ($isGameLaunch) { 4 } elseif ($isPilot) { 11 } else { 2 }))) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -TaskPath $path -Action $action -Principal $principal -Settings $settings | Out-Null
try {
    if ($isGameLaunch) {
        $receipt = 'C:\Users\pcgqa\AppData\Local\Temp\cloudgaming-gta-launch.json'
        Remove-Item -LiteralPath $receipt -ErrorAction SilentlyContinue
    } elseif ($agent.EndsWith('Stop-QAPilotGame.ps1')) {
        $receipt = 'C:\Users\pcgqa\AppData\Local\Temp\cloudgaming-gta-stop.txt'
        Remove-Item -LiteralPath $receipt -ErrorAction SilentlyContinue
    }
    Start-ScheduledTask -TaskName $name -TaskPath $path
    Start-Sleep -Seconds 3
    $waitSeconds = if ($isGameLaunch) { 205 } elseif ($isPilot) { 635 } else { 105 }
    for ($i=0; $i -lt $waitSeconds; $i++) {
        if ((Get-ScheduledTask -TaskName $name -TaskPath $path).State -ne 'Running') { break }
        Start-Sleep -Seconds 1
    }
    $result = (Get-ScheduledTaskInfo -TaskName $name -TaskPath $path).LastTaskResult
    if ($receipt -and (Test-Path -LiteralPath $receipt)) { Get-Content -Raw -LiteralPath $receipt }
    if ($result -ne 0) { throw "Interactive test task exit $result" }
} finally {
    $owned = Get-ScheduledTask -TaskName $name -TaskPath $path -ErrorAction SilentlyContinue
    if ($owned -and $owned.Actions.Arguments -eq $cmd) {
        Stop-ScheduledTask -InputObject $owned -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -InputObject $owned -Confirm:$false -ErrorAction SilentlyContinue
    }
}
'''
                if args.action == "gta-launch":
                    launch_args = (
                        r' -RequireNvidiaOutput -AppId 3240220 -TimeoutSeconds 180'
                        r' -ApprovedGameExecutable "G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe"'
                        r' -ReceiptPath "C:\Users\pcgqa\AppData\Local\Temp\cloudgaming-gta-launch.json"'
                    )
                elif args.action in {"graphics", "gta-local", "steam-signin", "gta-stop"}:
                    launch_args = ""
                elif args.action == "gta-display":
                    launch_args = " -ExternalOnly"
                else:
                    launch_args = " -Endpoint " + endpoint + {
                        "d3d": " -Nvidia", "gta": (" -PilotStun" if args.pilot_stun else "") if args.pilot_input else " -GtaEnhanced",
                        "gta-default": " -GtaEnhanced -UseWindowAdapter",
                        "d3d-dxgi": " -LocalDxgi -Nvidia",
                    }.get(args.action, "")
                command = (command.replace("__HELPER__", helper).replace("__FIXTURE__", fixture)
                           .replace("__ARGS__", launch_args.replace("'", "''")))
                code, output = run(io, POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                                   command, timeout=660 if args.pilot_input else 230 if args.action == "gta-launch" else 130,
                                   capture_errors=True)
            if code:
                raise RuntimeError(output.replace(ticket, "[probe]")[:2800])
            if args.action in {"gta-launch", "gta-stop"}:
                print(output)
            return
        if args.action in {"idle", "quiesce"}:
            payload = r"""
$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:ProgramData 'CloudGamingV2'
$fence = Join-Path $dir 'pearl-seat-fence.json'
$revision = if (Test-Path $fence) { (Get-Content -Raw $fence | ConvertFrom-Json).revision + 1 } else { 1 }
& (Join-Path $dir 'Control-QAPearlSeat.ps1') -Action __ACTION__ -GpuUuid '__GPU__' -IdleMemoryMaxMiB 512 -Session ([Guid]::NewGuid()) -Revision $revision
""".replace("__GPU__", GPU).replace("__ACTION__", "Resume" if args.action == "idle" else "Quiesce")
            code, output = run(io, POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                               "RemoteSigned", "-Command", payload, timeout=45, capture_errors=True)
            if code:
                raise RuntimeError("Pearl seat command failed. " + output[:600])
            print(json.dumps(json.loads(output)))
            return
        if args.action == "library":
            code, result = run_payload(io, "Test-QAWindowsLibrary.ps1", capture_errors=True)
            if code:
                raise RuntimeError("Windows library inventory failed. " + result[:600])
            print(json.dumps(json.loads(result)))
            return
        if args.action == "game-disk":
            code, output = run_payload(io, "Initialize-QAGameDisk.ps1", capture_errors=True)
            if code:
                raise RuntimeError("QA game disk verification failed. " + output[:600])
            print(json.dumps(json.loads(output)))
            return
        if args.action == "gpu":
            code, result = run(io, r"C:\Windows\System32\nvidia-smi.exe",
                               "--query-gpu=name,uuid,driver_version", "--format=csv,noheader")
            if code or GPU not in result:
                raise RuntimeError("Dedicated GPU is unavailable in Windows")
            print(result)
            return
        if args.action == "sync-clock":
            before = call(io, "guest-get-time")
            code, _ = run(io, r"C:\Windows\System32\tzutil.exe", "/s", "UTC")
            if code:
                raise RuntimeError("The pilot could not set Windows to UTC")
            now = time.time_ns()
            call(io, "guest-set-time", {"time": now})
            after = call(io, "guest-get-time")
            if abs(after - time.time_ns()) > 2_000_000_000:
                raise RuntimeError("Guest clock is still out of sync")
            print(json.dumps({"before_skew_ms": round((before - now) / 1e6),
                              "after_skew_ms": round((after - time.time_ns()) / 1e6)}))
            return
        if args.action == "cycle":
            upload_payload(io, "Control-QAPearlSeat.ps1")
            command = r"""
$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:ProgramData 'CloudGamingV2'
$fence = Join-Path $dir 'pearl-seat-fence.json'
$revision = if (Test-Path $fence) { (Get-Content $fence -Raw | ConvertFrom-Json).revision + 1 } else { 1 }
$operation = [Guid]::NewGuid()
$controller = Join-Path $dir 'Control-QAPearlSeat.ps1'
try {
    & $controller -Action Resume -GpuUuid '__GPU__' -IdleMemoryMaxMiB 512 -Session $operation -Revision $revision
    Start-Sleep -Seconds 15
} finally {
    & $controller -Action Quiesce -GpuUuid '__GPU__' -IdleMemoryMaxMiB 512 -Session $operation -Revision ($revision + 1)
}
""".replace("__GPU__", GPU)
            code, output = run(io, POWERSHELL, "-NoProfile", "-NonInteractive",
                               "-ExecutionPolicy", "RemoteSigned", "-Command", command, timeout=90, capture_errors=True)
            if code:
                raise RuntimeError(f"Windows task did not complete the Resume/Quiesce cycle. {output[:1000]}")
            print(json.dumps([json.loads(line) for line in output.splitlines()]))
            return
        if args.action in {"nvenc", "pearl"}:
            file = "Test-QANvenc.ps1" if args.action == "nvenc" else "Test-QAPearlMiner.ps1"
            code, result = run_payload(io, file, "-GpuUuid", GPU, timeout=180,
                                       capture_errors=args.action == "nvenc")
            if code:
                detail = f" {result[:1200]}" if args.action == "nvenc" else ""
                raise RuntimeError(f"{args.action} probe exited with code {code}.{detail}")
            print(json.dumps(json.loads(result)))
            return
        if args.action in {"activate", "network"}:
            exitcode, _ = run(io,POWERSHELL,"-NoProfile","-NonInteractive","-Command",
                "$a=@(Get-NetAdapter | Where-Object Status -eq Up); "
                "if ($a.Count -ne 1) { exit 2 }; "
                "Set-DnsClientServerAddress -InterfaceIndex $a[0].ifIndex -ServerAddresses '1.1.1.1' "
                "-ErrorAction Stop")
            if exitcode:
                raise RuntimeError("QA network adapter did not accept the DNS configuration")
            if args.action == "network":
                code, output = run(io, POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                    "$pool='global.pearlfortune.org'; "
                    "$resolved=@(Resolve-DnsName $pool -Type A -DnsOnly -QuickTimeout -ErrorAction Stop); "
                    "$socket=[Net.Sockets.TcpClient]::new(); "
                    "try { $t=$socket.ConnectAsync($pool,443); "
                    "if (-not $t.Wait(5000) -or -not $socket.Connected) { exit 2 }; "
                    "@{dns_answers=$resolved.Count;tcp_443=$true}|ConvertTo-Json -Compress "
                    "} finally { $socket.Dispose() }")
                if code:
                    raise RuntimeError("Guest pool lookup or TCP connection failed")
                print(json.dumps(json.loads(output)))
                return
            _code, output = run(io,CSCRIPT,"//NoLogo",SLMGR,"/ato")
            errors = re.findall(r"\b0x[0-9a-fA-F]{8}\b",output)
            print(json.dumps({"activation_error_codes":errors}))
        info = call(io,"guest-get-osinfo")
        status, license_status = run(io,CSCRIPT,"//NoLogo",SLMGR,"/xpr")
        _code, task = run(io,POWERSHELL,"-NoProfile","-NonInteractive","-Command",
                         r"(Get-ScheduledTask -TaskPath '\CloudGamingV2\' -TaskName 'Pearl-QA').State")
        print(json.dumps({"windows":info.get("pretty-name"),"build":info.get("build-id"),
                          "license_exit":status,"license_status":license_status,
                          "pearl_task_state":task if task in {"Disabled","Ready","Running"} else None}))
    finally:
        stream.close()


if __name__ == "__main__":
    main()
