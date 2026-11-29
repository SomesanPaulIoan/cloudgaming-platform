"""Check the single Windows QA guest over its private QEMU agent channel."""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import re
import socket
import time
from uuid import uuid4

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
    for attempt in range(3):
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(4)
            client.connect(str(DEVICE))
            with client.makefile("rwb", buffering=0) as stream:
                snapshot = time.monotonic_ns() % (2**53)
                try:
                    stream.write(b"\xff" + json.dumps({
                        "execute": "guest-sync-delimited", "arguments": {"id": snapshot},
                    }).encode() + b"\n")
                    synchronized = any(
                        response.startswith(b"\xff") and json.loads(response[1:]).get("return") == snapshot
                        for response in stream
                    )
                except (TimeoutError, ConnectionError):
                    synchronized = False
                if synchronized:
                    client.settimeout(12)
                    yield stream
                    return
        if attempt < 2:
            time.sleep(.25)
    raise RuntimeError("Unable to synchronize with Windows QEMU agent")


def call(stream, operation, args=None):
    request_id = uuid4().hex
    stream.write(json.dumps({"execute": operation, "arguments": args or {}, "id": request_id}).encode() + b"\n")
    for line in stream:
        if line.startswith(b"\xff"):
            continue  # A sync reply belongs to a different connection.
        result = json.loads(line)
        if result.get("id") != request_id:
            continue
        if "return" not in result:
            raise RuntimeError(f"Windows guest agent rejected {operation}")
        return result["return"]
    raise RuntimeError(f"Windows guest agent disconnected during {operation}")


def run(stream, path, *args, timeout=60, capture_errors=False, stdin=None):
    request = {"path": path, "arg": args, "capture-output": True}
    if stdin is not None:
        request["input-data"] = base64.b64encode(stdin).decode("ascii")
    pid = call(stream, "guest-exec", request)["pid"]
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


def read_guest_file(stream, path, max_chunks=96, chunk_size=24576):
    handle = call(stream, "guest-file-open", {"path": path, "mode": "rb"})
    chunks = []
    try:
        for _ in range(max_chunks):
            row = call(stream, "guest-file-read", {"handle": handle, "count": chunk_size})
            chunks.append(base64.b64decode(row.get("buf-b64", "")))
            if row["eof"]:
                return b"".join(chunks).decode("utf-8-sig", "replace")
        raise RuntimeError("Windows timing receipt exceeded the size limit.")
    finally:
        call(stream, "guest-file-close", {"handle": handle})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "activate", "network", "gpu", "nvenc", "pearl", "cycle", "sync-clock", "webrtc", "wgc", "gta", "gta-default", "d3d", "d3d-dxgi", "graphics", "gta-display", "gta-local", "gta-launch", "gta-running", "gta-native", "gta-stop", "gta-media-stop", "gta-input-timing", "gta-pipeline-timing", "gta-startup-timing", "gta-prepare", "gta-display-restore", "steam-signin", "idle", "quiesce", "game-disk", "library", "qa-autologon"))
    parser.add_argument("--ticket", type=Path)
    parser.add_argument("--pilot-input", action="store_true")
    parser.add_argument("--pilot-stun", action="store_true")
    parser.add_argument("--pilot-fec-percent", type=int, choices=(0, 10, 20))
    parser.add_argument("--pilot-lan", action="store_true")
    parser.add_argument("--pilot-direct-sender", action="store_true")
    parser.add_argument("--pilot-direct-audio", action="store_true")
    parser.add_argument("--pilot-gcc-1ms", action="store_true")
    parser.add_argument("--pilot-trace", action="store_true")
    parser.add_argument("--pilot-video-only", action="store_true")
    parser.add_argument("--pilot-video-kbps", type=int, choices=(5000, 8000, 12000, 15000))
    parser.add_argument("--pilot-gcc-follow", action="store_true")
    parser.add_argument("--pilot-opus-10ms", action="store_true")
    parser.add_argument("--pilot-whip-video-unsynced", action="store_true")
    parser.add_argument("--pilot-dxgi", action="store_true")
    parser.add_argument("--pilot-game-only", action="store_true")
    parser.add_argument("--pilot-data-channel", action="store_true")
    parser.add_argument("--gameplay-camera", action="store_true")
    parser.add_argument("--pre-encoder", action="store_true")
    parser.add_argument("--resume-paused-story", action="store_true")
    args = parser.parse_args()
    if (args.action in {"webrtc", "wgc", "gta", "gta-default", "d3d", "gta-media-stop"}) != bool(args.ticket):
        parser.error("A private QA ticket is required for WebRTC probes")
    if (args.pilot_stun or args.pilot_data_channel or args.pilot_dxgi or args.pilot_game_only) and not args.pilot_input:
        parser.error("Pilot transport options require the private player")
    if args.pilot_game_only and (args.pilot_dxgi or args.pilot_gcc_1ms or not args.pilot_data_channel):
        parser.error("Game-only requires window capture, its dedicated plugin, and DataChannel")
    if args.pilot_trace and not ((args.pilot_dxgi or args.pilot_game_only) and args.pilot_data_channel):
        parser.error("Timing trace requires verified GTA capture and DataChannel")
    if (args.pilot_whip_video_unsynced or args.pilot_video_only or args.pilot_opus_10ms) and not args.pilot_trace:
        parser.error("Media experiments require private pipeline tracing")
    if args.pilot_direct_audio and (not args.pilot_direct_sender or not args.pilot_game_only or args.pilot_video_only):
        parser.error("Direct audio requires the private Game-Only sender")
    if (args.pilot_video_kbps or args.pilot_gcc_follow) and not (args.pilot_video_only or args.pilot_direct_audio):
        parser.error("Video rate trials require a fixed pilot profile")
    if args.pilot_fec_percent is not None and (
        not (args.pilot_video_only or args.pilot_direct_audio) or args.pilot_video_kbps != 5000 or args.pilot_gcc_follow
    ):
        parser.error("FEC trials require fixed 5 Mbps video-only")
    if args.pilot_direct_sender and not (
        (args.pilot_lan or args.pilot_stun) and args.pilot_trace and (args.pilot_dxgi or args.pilot_game_only)
        and args.pilot_video_kbps == 5000 and args.pilot_fec_percent == 10 and not args.pilot_gcc_follow
    ):
        parser.error("Direct sender requires fixed 5 Mbps traced GTA QA and an explicit ICE route")
    if args.pilot_lan and (not args.pilot_data_channel or not args.pilot_trace or args.pilot_stun):
        parser.error("LAN QA requires traced DataChannel input and local ICE")
    if args.pilot_gcc_1ms and not args.pilot_direct_sender:
        parser.error("GCC pacing QA requires the direct sender")
    if args.pilot_video_only and args.pilot_opus_10ms:
        parser.error("Opus requires audio")
    if args.pilot_input and args.action != "gta":
        parser.error("Pilot input is only available with the GTA sender")
    if args.pre_encoder and not (args.action == "gta-local" and args.gameplay_camera):
        parser.error("The pre-encoder probe requires the local gameplay camera")
    if args.gameplay_camera and args.action != "gta-local":
        parser.error("Camera motion is only available for local GTA comparisons")
    if args.resume_paused_story and not args.gameplay_camera:
        parser.error("Resuming paused Story Mode requires a local camera comparison")
    stream = channel()
    try:
        io = next(stream)
        if args.action == "qa-autologon":
            credentials = WORKSPACE / "local-qa-account.json"
            if credentials.is_symlink() or credentials.stat().st_mode & 0o077:
                raise RuntimeError("Expected the private QA credential file")
            account = json.loads(credentials.read_text())
            if account.get("username", "").lower() != "pcgqa":
                raise RuntimeError("Expected the local pilot account")
            payload = upload_payload(io, "Enable-QAPilotAutologon.ps1")
            code, output = run(io, POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                               "RemoteSigned", "-File", payload, capture_errors=True,
                               stdin=account["password"].encode())
            if code or output != "QA_AUTOLOGON_CONFIGURED":
                raise RuntimeError("Windows did not configure the QA automatic sign-in. " + output[:250])
            print(output)
            return
        if args.action == "gta-media-stop":
            ticket = args.ticket.read_text().strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{32}", ticket):
                raise ValueError("Invalid QA media capability")
            task_name = "WebRTC-Window-QA-" + sha256(ticket.encode("ascii")).hexdigest()[:12]
            command = r"""
$ErrorActionPreference='Stop'
$path = '\CloudGamingV2\'
function Find-PilotTask([string]$Name) {
    Get-ScheduledTask -TaskPath $path -ErrorAction Stop |
        Where-Object TaskName -eq $Name
}
$task = Find-PilotTask '__TASK__'
if (!$task) {
    $task = Find-PilotTask 'WebRTC-Window-QA' |
        Where-Object { $_.Actions.Arguments -like '*__TICKET__/whip*' }
}
if (!$task) { exit 0 }
if ($task.Actions.Arguments -notmatch '(Test-QAWebRtc|Start-QAPilotMedia)\.ps1' -or
    $task.Actions.Arguments -notlike '*__TICKET__/whip*') { throw 'Another task owns the pilot sender.' }
if ($task.State -in @('Running','Queued')) {
    try { Stop-ScheduledTask -InputObject $task -ErrorAction Stop }
    catch {
        $task = Find-PilotTask $task.TaskName
        if (!$task) { exit 0 }
        if ($task.State -in @('Running','Queued') -or $task.Actions.Arguments -notlike '*__TICKET__/whip*') { throw }
    }
}
try { Unregister-ScheduledTask -InputObject $task -Confirm:$false -ErrorAction Stop }
catch {
    # The task can unregister itself after the lease is revoked.
    if (Find-PilotTask $task.TaskName) { throw }
}
""".replace("__TICKET__", ticket).replace("__TASK__", task_name)
            code, output = run(io, POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                               command, timeout=65, capture_errors=True)
            if code:
                raise RuntimeError("Pilot sender cleanup could not be confirmed. " + output.replace(ticket, "[probe]"))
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
            for _ in range(2):
                code, output = run(io, POWERSHELL, "-NoProfile", "-NonInteractive",
                                   "-ExecutionPolicy", "RemoteSigned", "-Command", command, timeout=30, capture_errors=True)
                if code == 0 and output in {"GTA_RUNNING", "GTA_STOPPED"}:
                    break
            if code != 0 or output not in {"GTA_RUNNING", "GTA_STOPPED"}:
                raise RuntimeError("The GTA pilot process could not be verified: " + (output.splitlines() or ["missing status"])[0][:160])
            print(output)
            return
        if args.action == "gta-native":
            upload_payload(io, "Get-QAGameImage.ps1")
            code, output = run_payload(io, "Measure-QAGtaPresents.ps1", timeout=40, capture_errors=True)
            if code:
                raise RuntimeError(output)
            print(output)
            return
        if args.action == "gta-pipeline-timing":
            prefix = r"C:\Users\pcgqa\AppData\Local\Temp"
            try:
                output = read_guest_file(io, prefix + r"\cloudgaming-gta-pipeline-timing.log", max_chunks=192, chunk_size=65536)
            except RuntimeError:
                output = read_guest_file(io, prefix + r"\cloudgaming-wgc-probe.stderr.stdout")
            trace = [line for line in output.splitlines() if line.startswith("PILOT_FRAME ")]
            if not trace:
                raise RuntimeError("No completed Windows pipeline trace.")
            print("\n".join(trace))
            return
        if args.action == "gta-startup-timing":
            receipt = r"C:\Users\pcgqa\AppData\Local\Temp\cloudgaming-gta-startup-timing.log"
            text = read_guest_file(io, receipt, max_chunks=2, chunk_size=4096)
            timings = {phase: int(ms) for phase, ms in re.findall(r"^([a-z-]+) ([0-9]+)\s*$", text, re.M)}
            if not timings:
                raise RuntimeError("No Windows startup timing receipt.")
            print(json.dumps(timings))
            return
        if args.action == "gta-input-timing":
            output = read_guest_file(
                io, r"C:\Users\pcgqa\AppData\Local\Temp\cloudgaming-qa-input-timing.json", max_chunks=128,
            )
            print(json.dumps(json.loads(output)))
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
                fixture = {"gta-stop": "Stop-QAPilotGame.ps1", "gta-launch": "Start-QAGame.ps1", "gta-local": "Measure-QAGtaCapture.ps1", "gta-display": "Place-QAGtaWindow.ps1", "gta": "Test-QAWebRtc.ps1", "gta-default": "Test-QAWebRtc.ps1", "graphics": "Test-QAGraphics.ps1", "steam-signin": "Test-QASteamSignIn.ps1",
                           "d3d": "Show-QADirect3D.ps1",
                           "d3d-dxgi": "Show-QADirect3D.ps1"}.get(args.action, "Show-QAWebRtcPattern.ps1")
                helpers = []
                if args.pilot_input:
                    fixture = "Start-QAPilotMedia.ps1"
                    helpers.extend(("Run-QAPilotInput.ps1", "QAPilotSendInput.cs"))
                    if args.pilot_data_channel:
                        helpers.append("PilotGst.cs")
                if args.action in {"gta", "gta-default", "gta-local", "gta-launch", "gta-stop"}:
                    helpers.append("Get-QAGameImage.ps1")
                if args.gameplay_camera:
                    helpers.append("QAPilotSendInput.cs")
                if args.action in {"gta", "gta-default", "gta-launch"}:
                    helpers.append("Test-QAGraphics.ps1")
                files = ("Test-QAWebRtc.ps1", fixture, *helpers)
                for file in dict.fromkeys(files):
                    upload_payload(io, file)
                helper = "".join(f",'{file}'" for file in dict.fromkeys(helpers))
                command = r'''
$ErrorActionPreference='Stop'
$identity = (Get-CimInstance Win32_ComputerSystem).UserName
if ($identity -notmatch '\\pcgqa$') { throw 'The guest must be signed in as the local QA operator.' }
$path = '\CloudGamingV2\'
$name = '__TASK__'
if (Get-ScheduledTask -TaskPath $path -TaskName 'WebRTC-Window-QA*' -ErrorAction SilentlyContinue) {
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
$extended = $isPilot -and $cmd -match '(?:^| )-PilotTrace(?: |$)'
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::FromMinutes($(if ($extended) { 14 } elseif ($isGameLaunch) { 4 } elseif ($isPilot) { 11 } else { 2 }))) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -TaskPath $path -Action $action -Principal $principal -Settings $settings | Out-Null
try {
    if ($isGameLaunch) {
        $receipt = 'C:\Users\pcgqa\AppData\Local\Temp\cloudgaming-gta-launch.json'
        Remove-Item -LiteralPath $receipt -ErrorAction SilentlyContinue
    } elseif ($agent.EndsWith('Stop-QAPilotGame.ps1')) {
        $receipt = 'C:\Users\pcgqa\AppData\Local\Temp\cloudgaming-gta-stop.txt'
        Remove-Item -LiteralPath $receipt -ErrorAction SilentlyContinue
    } elseif ($agent.EndsWith('Measure-QAGtaCapture.ps1')) {
        $receipt = 'C:\Users\pcgqa\AppData\Local\Temp\cloudgaming-gta-capture-comparison.json'
        Remove-Item -LiteralPath $receipt -ErrorAction SilentlyContinue
    }
    Start-ScheduledTask -TaskName $name -TaskPath $path
    Start-Sleep -Seconds 3
    $waitSeconds = if ($extended) { 785 } elseif ($isGameLaunch) { 205 } elseif ($isPilot) { 635 } else { 105 }
    for ($i=0; $i -lt $waitSeconds; $i++) {
        $owned = Get-ScheduledTask -TaskName $name -TaskPath $path -ErrorAction SilentlyContinue
        if (!$owned -and $isPilot) { exit 0 }
        if (!$owned -or $owned.State -notin @('Running','Queued')) { break }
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
                elif args.action == "gta-local" and args.gameplay_camera:
                    launch_args = " -GameplayCamera"
                    if args.resume_paused_story:
                        launch_args += " -ResumePausedStory"
                    if args.pre_encoder:
                        launch_args += " -PreEncoder"
                elif args.action in {"graphics", "gta-local", "steam-signin", "gta-stop"}:
                    launch_args = ""
                elif args.action == "gta-display":
                    launch_args = " -ExternalOnly"
                else:
                    pilot_args = []
                    if args.pilot_fec_percent is not None:
                        pilot_args.extend(("-PilotFecPercent", str(args.pilot_fec_percent)))
                    if args.pilot_direct_sender:
                        pilot_args.append("-PilotDirectSender")
                    if args.pilot_direct_audio:
                        pilot_args.append("-PilotDirectAudio")
                    if args.pilot_gcc_1ms:
                        pilot_args.append("-PilotGcc1ms")
                    if args.pilot_lan:
                        pilot_args.append("-PilotLan")
                    if args.pilot_stun:
                        pilot_args.append("-PilotStun")
                    if args.pilot_trace:
                        pilot_args.append("-PilotTrace")
                    if args.pilot_video_only:
                        pilot_args.append("-PilotVideoOnly")
                    if args.pilot_video_only or args.pilot_direct_audio:
                        if args.pilot_video_kbps:
                            pilot_args.extend(("-PilotVideoKbps", str(args.pilot_video_kbps)))
                        if args.pilot_gcc_follow:
                            pilot_args.append("-PilotGccFollow")
                    if args.pilot_opus_10ms:
                        pilot_args.append("-PilotOpus10ms")
                    if args.pilot_whip_video_unsynced:
                        pilot_args.append("-PilotWhipVideoUnsynced")
                    if args.pilot_dxgi:
                        pilot_args.append("-PilotDxgi")
                    if args.pilot_game_only:
                        pilot_args.append("-PilotGameOnly")
                    if args.pilot_data_channel:
                        pilot_args.append("-PilotDataChannel")
                    launch_args = " -Endpoint " + endpoint + {
                        "d3d": " -Nvidia", "gta": (" " + " ".join(pilot_args)) if args.pilot_input else " -GtaEnhanced",
                        "gta-default": " -GtaEnhanced -UseWindowAdapter",
                        "d3d-dxgi": " -LocalDxgi -Nvidia",
                    }.get(args.action, "")
                task_name = "WebRTC-Window-QA"
                if args.action == "gta" and args.pilot_input:
                    task_name += "-" + sha256(ticket.encode("ascii")).hexdigest()[:12]
                command = (command.replace("__HELPER__", helper).replace("__FIXTURE__", fixture)
                           .replace("__TASK__", task_name)
                           .replace("__ARGS__", launch_args.replace("'", "''")))
                code, output = run(io, POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                                   command, timeout=810 if args.pilot_trace else 660 if args.pilot_input else 230 if args.action == "gta-launch" else 130,
                                   capture_errors=True)
            if code:
                if args.action == "gta" and args.pilot_trace:
                    for receipt in ("cloudgaming-gta-launcher.failure", "cloudgaming-gta-probe.failure"):
                        path = "C:\\Users\\pcgqa\\AppData\\Local\\Temp\\" + receipt
                        try:
                            detail = read_guest_file(io, path, max_chunks=2, chunk_size=4096).strip()
                        except (OSError, RuntimeError):
                            continue
                        if detail:
                            output = detail + "\n" + output
                raise RuntimeError(output.replace(ticket, "[probe]")[:2800])
            if args.action in {"gta-launch", "gta-stop", "gta-local"}:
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
