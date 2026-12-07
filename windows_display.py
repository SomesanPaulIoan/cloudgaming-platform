"""Install the reviewed GOLDEN evaluation monitor inside the disposable VM."""
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep

from windows_save_qga import POWERSHELL, WindowsSaveQga, powershell, ready_agent


ARTIFACTS = {
    "VirtualDisplaySetupConsole.exe": "7375cd17e94d18a5dd56af812b036db1dadd7778f9b71a2c5aa457dcdc621ef4",
    "DisplayControl.exe": "c170650a2ee45c9c2bd2cc998ca89a08cb25222c4bb72038b33e2aeb94771801",
}
TARGET = r"C:\Program Files\CloudGaming\Display"
PERSISTENT_CONNECT = r"""
$ErrorActionPreference = 'Stop'
$root = 'C:\Program Files\CloudGaming\Display'
$control = Join-Path $root 'DisplayControl.exe'
$approvedHash = 'C170650A2EE45C9C2BD2CC998CA89A08CB25222C4BB72038B33E2AEB94771801'
while ($true) {
    try {
        if ((Get-FileHash -LiteralPath $control).Hash -ne $approvedHash) {
            throw 'The persistent display controller failed integrity verification.'
        }
        $info = [Diagnostics.ProcessStartInfo]::new($control, 'connect')
        $info.UseShellExecute = $false
        $info.RedirectStandardInput = $true
        $info.CreateNoWindow = $true
        $child = [Diagnostics.Process]::Start($info)
        try { $child.WaitForExit() } finally {
            if (!$child.HasExited) { $child.Kill() }
        }
    } catch {
        Start-Sleep -Seconds 2
    }
}
"""


def display_command(send, code, *, timeout=25):
    return powershell(send, ["-NoProfile", "-NonInteractive", "-Command",
                            "$ErrorActionPreference='Stop';" + code], timeout=timeout)


def prepare_display(runtime, directory):
    console = runtime.sockets / "agent.sock"
    with ready_agent(console) as send:
        verified = display_command(send, """
$monitor = Get-CimInstance Win32_VideoController | Where-Object {
    $_.Name -eq 'Titan Virtual Display Studio' -and $_.Status -eq 'OK' -and
    $_.CurrentHorizontalResolution -eq 1920 -and $_.CurrentVerticalResolution -eq 1080 -and
    $_.CurrentRefreshRate -eq 60
}
if ($monitor) { 'DISPLAY_ALREADY_READY' }
""")
        if verified == "DISPLAY_ALREADY_READY":
            return
        display_command(send, f"""
$null=[IO.Directory]::CreateDirectory('{TARGET}')
if ((Get-Item -LiteralPath '{TARGET}').Attributes -band [IO.FileAttributes]::ReparsePoint) {{
    throw 'Unexpected Windows display directory.'
}}
""")
        for name, digest in ARTIFACTS.items():
            binary = (Path(directory) / name).read_bytes()
            if sha256(binary).hexdigest() != digest:
                raise RuntimeError("Windows display package did not match the reviewed build")
            target = f"{TARGET}\\{name}"
            fingerprint = f"""
if (Test-Path -LiteralPath '{target}') {{
    $item = Get-Item -LiteralPath '{target}' -Force
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {{
        throw 'Unexpected Windows display artifact path.'
    }}
    (Get-FileHash -LiteralPath '{target}').Hash
}}
"""
            actual = display_command(send, fingerprint)
            if not actual:
                WindowsSaveQga._write(send, target, binary)
                actual = display_command(send, fingerprint)
            if actual.lower() != digest:
                raise RuntimeError("Windows display artifact was corrupted in transit")
        boot = display_command(send, '(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToFileTimeUtc()')
        result = display_command(send, f"""
$driver = Get-PnpDevice -Class Display -PresentOnly -ErrorAction SilentlyContinue |
    Where-Object {{ $_.FriendlyName -eq 'Titan Virtual Display Studio' -and $_.Status -eq 'OK' }}
if ($driver) {{ '0'; return }}
$setup=Start-Process -FilePath '{TARGET}\\VirtualDisplaySetupConsole.exe' -ArgumentList '/install' -Wait -PassThru -WindowStyle Hidden
$setup.ExitCode
""", timeout=60)
        if result == "3010":
            send("guest-exec", {"path": r"C:\Windows\System32\shutdown.exe", "arg": ["/r", "/t", "0"],
                                "capture-output": False})
        elif result != "0":
            raise RuntimeError("The reviewed Windows display package did not install")

    if result == "3010":
        deadline = monotonic() + 120
        while monotonic() < deadline:
            sleep(3)
            try:
                with ready_agent(console, timeout=5) as send:
                    current = display_command(send, '(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToFileTimeUtc()')
                    if current != boot:
                        break
            except (OSError, RuntimeError):
                continue
        else:
            raise RuntimeError("The Windows display installation reboot did not complete")

    with ready_agent(console) as send:
        helper = rf"{TARGET}\ConnectPersistentDisplay.ps1"
        WindowsSaveQga._write(send, helper, PERSISTENT_CONNECT.strip().encode("utf-8"))
        receipt = display_command(send, f"""
$control='{TARGET}\\DisplayControl.exe'
$taskPath='\\CloudGamingV2\\'
$taskName='PersistentVirtualDisplay'
$previous=Get-ScheduledTask -TaskName $taskName -TaskPath $taskPath -ErrorAction SilentlyContinue
if ($previous) {{
    $currentMonitor = Get-CimInstance Win32_VideoController | Where-Object {{
        $_.Name -eq 'Titan Virtual Display Studio' -and $_.CurrentHorizontalResolution -eq 1920 -and
        $_.CurrentVerticalResolution -eq 1080 -and $_.CurrentRefreshRate -eq 60
    }}
    if ($currentMonitor) {{
        if ($previous.State -ne 'Running') {{
            Start-ScheduledTask -InputObject $previous
            for ($attempt = 0; $attempt -lt 30; ++$attempt) {{
                if ((Get-ScheduledTask -TaskName $taskName -TaskPath $taskPath).State -eq 'Running') {{
                    break
                }}
                Start-Sleep -Milliseconds 250
            }}
        }}
        'DISPLAY_READY'
        return
    }}
}}
if ($previous) {{
    if ($previous.State -eq 'Running') {{
        Stop-ScheduledTask -InputObject $previous
        for ($attempt = 0; $attempt -lt 20; ++$attempt) {{
            if ((Get-ScheduledTask -TaskName $taskName -TaskPath $taskPath).State -ne 'Running') {{ break }}
            Start-Sleep -Milliseconds 250
        }}
    }}
    Unregister-ScheduledTask -TaskName $taskName -TaskPath $taskPath -Confirm:$false
}}
$action=New-ScheduledTaskAction -Execute "$PSHOME\\powershell.exe" -Argument (
    '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + {helper!r} + '"')
$settings=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1)
$trigger=New-ScheduledTaskTrigger -AtStartup
Register-ScheduledTask -TaskName $taskName -TaskPath $taskPath -Action $action -Trigger $trigger `
    -Settings $settings -User SYSTEM -RunLevel Highest -Force | Out-Null
Start-ScheduledTask -TaskName $taskName -TaskPath $taskPath
for ($attempt=0; $attempt -lt 30; ++$attempt) {{
    $state = & $control status | Out-String
    $monitor = Get-CimInstance Win32_VideoController | Where-Object {{
        $_.Name -eq 'Titan Virtual Display Studio' -and $_.CurrentHorizontalResolution -eq 1920 -and
        $_.CurrentVerticalResolution -eq 1080 -and $_.CurrentRefreshRate -eq 60
    }}
    if ($state -match 'Monitor: connected\\.' -and $monitor) {{
        $task=Get-ScheduledTask -TaskName $taskName -TaskPath $taskPath
        if ($task.State -eq 'Running') {{ 'DISPLAY_READY'; return }}
    }}
    Start-Sleep -Seconds 1
}}
throw 'No approved 1080p60 Windows display appeared.'
""", timeout=50)
        if receipt != "DISPLAY_READY":
            raise RuntimeError("Windows display setup did not produce its receipt")
