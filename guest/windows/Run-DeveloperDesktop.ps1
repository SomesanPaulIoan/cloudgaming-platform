# Full-desktop input and telemetry loop for the dedicated administrator seat.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Pipeline,
    [Parameter(Mandatory)]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[A-Za-z0-9_-]{32}/whip$')]
    [string]$WhipEndpoint,
    [switch]$PilotLan,
    [ValidateSet(-1,0,10,20)][int]$PilotFecPercent = -1,
    [ValidateSet(0,5000,8000,12000,15000,20000,25000)][int]$PilotVideoKbps = 0,
    [ValidateSet(0,10,20,30)][int]$PilotPlayoutMaxMs = 0,
    [switch]$PilotWhipVideoUnsynced,
    [switch]$PilotStartupTrace,
    [switch]$PilotTelemetry,
    [ValidatePattern('^Local\\CloudGamingPilot-[a-f0-9]{32}$')]
    [string]$PilotStopEvent
)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'The developer desktop requires an elevated administrator token.'
}
$session = (Get-Process -Id $PID).SessionId
if ($session -eq 0) { throw 'The developer desktop requires an interactive session.' }
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QADeveloperDesktop {
    [DllImport("user32.dll")] static extern IntPtr GetShellWindow();
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
    public static bool InteractiveDesktop() { return GetShellWindow() != IntPtr.Zero; }
}
'@
if (![QADeveloperDesktop]::InteractiveDesktop()) {
    throw 'The developer Windows desktop is not initialized.'
}
$startup = [Diagnostics.Stopwatch]::StartNew()
function Trace-DeveloperStartup([string]$Phase) {
    if ($PilotStartupTrace) {
        Add-Content -LiteralPath (Join-Path $env:TEMP 'cloudgaming-gta-startup-timing.log') `
            -Value "$Phase $($startup.ElapsedMilliseconds)"
    }
}
Trace-DeveloperStartup 'developer-input-entry'
$gstreamerRoot = [Environment]::GetEnvironmentVariable(
    'GSTREAMER_1_0_ROOT_MSVC_X86_64', 'Machine')
if (!$gstreamerRoot) { $gstreamerRoot = 'C:\gstreamer\1.0\msvc_x86_64' }
$gstreamerBin = Join-Path $gstreamerRoot 'bin'
if (!(Test-Path -LiteralPath (Join-Path $gstreamerBin 'gstreamer-1.0-0.dll') -PathType Leaf)) {
    throw 'The trusted GStreamer installation is unavailable.'
}
$env:GSTREAMER_1_0_ROOT_MSVC_X86_64 = $gstreamerRoot
$env:PATH = $gstreamerBin + ';' + $env:PATH
$nvmlRoot = Join-Path $env:ProgramFiles 'NVIDIA Corporation\NVSMI'
if (Test-Path -LiteralPath (Join-Path $nvmlRoot 'nvml.dll') -PathType Leaf) {
    $env:PATH = $nvmlRoot + ';' + $env:PATH
}
$description = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Pipeline))
$captureSource = Join-Path $PSScriptRoot 'PilotGst.cs'
Add-Type -Path $captureSource
Trace-DeveloperStartup 'developer-input-compiled'
if (-not ('QAPilotInput' -as [type])) {
    Add-Type -Path (Join-Path $PSScriptRoot 'QAPilotSendInput.cs')
}
$gst = [PilotGst]::new()
$stopRequested = if ($PilotStopEvent) {
    [Threading.EventWaitHandle]::OpenExisting($PilotStopEvent)
} else { $null }
$held = [Collections.Generic.HashSet[int]]::new()
$mouse = 0
$lastControl = -1
$lastMotion = -1
$readySent = $false
$accepted = 0
$received = 0
$buttonBits = @(1,2,4)
$buttonFlags = @{ 1 = 2; 2 = 8; 4 = 32 }
$receipt = Join-Path $env:TEMP 'cloudgaming-developer-input-status.txt'
Set-Content -LiteralPath $receipt -Value 'STARTING' -Encoding Ascii

function Release-DeveloperInput {
    foreach ($key in @($held)) {
        if ([QAPilotInput]::Keyboard($key,$false)) { $null = $held.Remove($key) }
    }
    if (($script:mouse -band 1) -and [QAPilotInput]::Pointer(0,0,4)) {
        $script:mouse = $script:mouse -bxor 1
    }
    if (($script:mouse -band 2) -and [QAPilotInput]::Pointer(0,0,16)) {
        $script:mouse = $script:mouse -bxor 2
    }
    if (($script:mouse -band 4) -and [QAPilotInput]::Pointer(0,0,64)) {
        $script:mouse = $script:mouse -bxor 4
    }
}

function Send-ControlPacket([PilotGst+Packet]$packet) {
    $data = ConvertFrom-Json -InputObject $packet.Json
    if ($null -eq $data.keys -or
            $data.keys.Count -gt 24 -or
            $data.buttons -isnot [int] -or
            $data.buttons -lt 0 -or $data.buttons -gt 7 -or
            $data.dx -isnot [int] -or $data.dy -isnot [int] -or
            [Math]::Abs([long]$data.dx) -gt 2400 -or
            [Math]::Abs([long]$data.dy) -gt 2400) {
        return 0
    }
    $keys = @($data.keys | Where-Object {
        $_ -is [int] -and $_ -ge 1 -and $_ -le 254
    } | Select-Object -Unique)
    foreach ($key in @($held | Where-Object { $_ -notin $keys })) {
        if ([QAPilotInput]::Keyboard($key,$false)) { $null = $held.Remove($key) }
    }
    foreach ($key in $keys) {
        if (!$held.Contains($key) -and [QAPilotInput]::Keyboard($key,$true)) {
            $null = $held.Add($key)
        }
    }
    if ($null -ne $data.absolute -and
            $data.absolute.x -is [int] -and
            $data.absolute.y -is [int] -and
            $data.absolute.x -ge 0 -and $data.absolute.x -le 10000 -and
            $data.absolute.y -ge 0 -and $data.absolute.y -le 10000) {
        $null = [QAPilotInput]::PointerAtDesktopPosition(
            $data.absolute.x, $data.absolute.y)
    }
    if ($data.wheel -is [int] -and $data.wheel -ne 0 -and
            [Math]::Abs([long]$data.wheel) -le 480 -and
            $data.wheel % 120 -eq 0) {
        $null = [QAPilotInput]::Wheel($data.wheel)
    }
    foreach ($button in $buttonBits) {
        if (!(($script:mouse -bxor $data.buttons) -band $button)) { continue }
        $flag = $buttonFlags[$button]
        if (!($data.buttons -band $button)) { $flag *= 2 }
        if ([QAPilotInput]::Pointer(0,0,$flag)) {
            $script:mouse = $script:mouse -bxor $button
        }
    }
    return 1
}

try {
    $gst.Start($description, $WhipEndpoint, $PilotWhipVideoUnsynced.IsPresent,
        $PilotLan.IsPresent, $PilotFecPercent, $PilotVideoKbps,
        $PilotPlayoutMaxMs, $false, $PilotTelemetry.IsPresent)
    Trace-DeveloperStartup 'developer-input-ready'
    $nextTelemetry = [Diagnostics.Stopwatch]::GetTimestamp()
    while (!$stopRequested -or !$stopRequested.WaitOne(0)) {
        if ($gst.LeaseLost) { break }
        $errorMessage = $gst.CheckError()
        if ($errorMessage) {
            # Closing the browser tears down the SCTP data channels before the
            # media sender is explicitly retired. Keep the sole desktop sender
            # alive while no peer is attached; the controller rotates the
            # generation only when the same VM is connected again.
            $sctpDisconnect =
                ($errorMessage -match 'gstsctpenc\.c|SCTP association went into error state') -and
                ($errorMessage -match 'Could not write to resource|Failed to send data|SCTP association went into error state|SCTP_SEND_FAILED_EVENT')
            if (!$sctpDisconnect) {
                throw $errorMessage
            }
        }
        $gst.PublishProof()
        $now = [Diagnostics.Stopwatch]::GetTimestamp()
        if ($PilotTelemetry -and
                ($now - $nextTelemetry) -ge ([Diagnostics.Stopwatch]::Frequency / 4)) {
            $nextTelemetry = $now
            if ($gst.ControlOpen) { $gst.PublishTelemetry() }
        }
        $processed = 0
        while ($true) {
            $control = $gst.TakeControlUpdate()
            if (!$control) { break }
            $processed += (Send-ControlPacket $control)
            $lastControl = [Math]::Max($lastControl, [long]$control.Sequence)
            $received++
            $accepted++
            if (!$readySent) {
                $deadline = [DateTime]::UtcNow.AddSeconds(3)
                while (!$gst.ControlOpen -and [DateTime]::UtcNow -lt $deadline) {
                    Start-Sleep -Milliseconds 25
                }
                if ($gst.ControlOpen) { $gst.SendInputReady() }
                $readySent = $true
            }
        }
        $motion = $gst.Latest()
        if ($motion -and $motion.Motion -and $motion.Sequence -gt $lastMotion -and
                $motion.AgeMs -le 75 -and $motion.AgeMs + $motion.ProofAgeMs -lt 300) {
            $lastMotion = $motion.Sequence
            $data = ConvertFrom-Json -InputObject $motion.Json
            if ($data.dx -is [int] -and $data.dy -is [int] -and
                    ([Math]::Abs([long]$data.dx) -gt 0 -or
                     [Math]::Abs([long]$data.dy) -gt 0) -and
                    [QAPilotInput]::DesktopPointer($data.dx, $data.dy)) {
                $accepted++
                $processed++
            }
            $received++
        }
        if (!$processed) { $gst.WaitForInput(2) }
    }
} finally {
    Release-DeveloperInput
    if ($stopRequested) { $stopRequested.Dispose() }
    Set-Content -LiteralPath $receipt -Encoding Ascii `
        -Value "RELEASED accepted=$accepted received=$received"
    if ($gst) { $gst.Dispose() }
}
