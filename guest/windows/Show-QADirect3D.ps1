# An interactive, bounded Direct3D11 present loop for the private QA console.
[CmdletBinding()]
param([Parameter(Mandatory)]
      [ValidatePattern('^http://10\.0\.2\.2:18751/[a-zA-Z0-9_-]{32}/whip$')][string]$Endpoint,
      [switch]$LocalDxgi,
      [switch]$Nvidia,
      [ValidateSet(1920,2560)][int]$Width = 2560,
      [ValidateSet(1080,1440)][int]$Height = 1440,
      [ValidateRange(90,750)][int]$DurationSeconds = 180,
      [ValidateRange(0,65535)][int]$IceMinPort = 0,
      [ValidateRange(0,65535)][int]$IceMaxPort = 0,
      [ValidateSet(0,5000,8000,12000,15000,20000,25000)][int]$VideoKbps = 25000,
      [ValidateSet(0,10,20)][int]$FecPercent = 10,
      [ValidateSet(0,10,20,30)][int]$PlayoutMaxMs = 10)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class QAPatternDpi {
    [DllImport("user32.dll")]
    static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    public static bool Enable() { return SetProcessDpiAwarenessContext(new IntPtr(-4)); }
}
'@
if (![QAPatternDpi]::Enable()) { throw 'Could not enable per-monitor DPI awareness.' }
$diagnosticDirectory = 'C:\ProgramData\CloudGamingPatternQA\latest'
$null = [IO.Directory]::CreateDirectory($diagnosticDirectory)
$diagnosticLog = Join-Path $diagnosticDirectory 'direct3d-session.log'
$directSource = $env:PCG_QA_DIRECT_SOURCE -eq '1' -or
    (Test-Path -LiteralPath 'C:\ProgramData\CloudGamingPatternQA\direct-source' -PathType Leaf)
Set-Content -LiteralPath $diagnosticLog -Value (
    (Get-Date).ToUniversalTime().ToString('o') + ' START') -Encoding UTF8
trap {
    Add-Content -LiteralPath $diagnosticLog -Value (
        (Get-Date).ToUniversalTime().ToString('o') + ' ERROR ' + ($_ | Out-String)) -Encoding UTF8
    exit 1
}
if (($Width -eq 1920 -and $Height -ne 1080) -or
    ($Width -eq 2560 -and $Height -ne 1440)) { throw 'Unsupported test resolution.' }
$AdapterIndex = -1
if ($Nvidia) {
    $inventory = Join-Path $env:TEMP 'cloudgaming-qa-graphics.json'
    Add-Content -LiteralPath $diagnosticLog -Value (
        (Get-Date).ToUniversalTime().ToString('o') + ' TEMP ' + $env:TEMP +
        ' INVENTORY_BEFORE=' + (Test-Path -LiteralPath $inventory)) -Encoding UTF8
    # Renderer startup must prove D3D11 support, not only reuse an earlier
    # topology-only probe whose D3D11 result is null.
    $probeOutput = & (Join-Path $PSScriptRoot 'Test-QAGraphics.ps1') 2>&1
    Add-Content -LiteralPath $diagnosticLog -Value (
        (Get-Date).ToUniversalTime().ToString('o') + ' PROBE ' + ($probeOutput | Out-String)) -Encoding UTF8
    Add-Content -LiteralPath $diagnosticLog -Value (
        (Get-Date).ToUniversalTime().ToString('o') + ' INVENTORY_AFTER=' +
        (Test-Path -LiteralPath $inventory)) -Encoding UTF8
    $adapterInventory = @(Get-Content -Raw -LiteralPath $inventory | ConvertFrom-Json)
    $adapterInventory = @($adapterInventory | ForEach-Object {
        if ($_.PSObject.Properties.Name -contains 'value') { $_.value } else { $_ }
    })
    $adapters = @($adapterInventory |
        Where-Object {$_.Vendor -eq 4318 -and
                      -not $_.Software -and $_.D3D11 -eq '0x00000000'})
    if ($adapters.Count -gt 1) {
        $adapters = @($adapters | Where-Object {$_.Outputs | Where-Object {$_.Attached}})
    }
    if ($adapters.Count -ne 1 -or $adapters[0].Index -lt 0 -or $adapters[0].Index -gt 15) {
        throw 'Expected one enumerated hardware NVIDIA render adapter.'
    }
    $AdapterIndex = [int]$adapters[0].Index
}
$root = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64','Machine')
if (-not $root) { $root = 'C:\gstreamer\1.0\msvc_x86_64' }
$gst = Join-Path $root 'bin\gst-launch-1.0.exe'
$patternExe = Join-Path $PSScriptRoot 'QAPatternSwapchain.exe'
$patternSha256 = '46831b01fa2d626322526dce8e00c46b6b6ae521e07889eaebf10367f4a17129'
if (!(Test-Path -LiteralPath $patternExe -PathType Leaf) -or
    (Get-FileHash -LiteralPath $patternExe -Algorithm SHA256).Hash.ToLowerInvariant() -ne
        $patternSha256) {
    throw 'The reviewed native Direct3D11 pattern executable is unavailable.'
}
$argsRender = @('--width', $Width, '--height', $Height,
    '--seconds', ($DurationSeconds + 180))
$renderLog = Join-Path $env:TEMP 'cloudgaming-direct3d-render.log'
$probeLog = Join-Path $env:TEMP 'cloudgaming-direct3d-sender.log'
$renderer = Start-Process $patternExe -ArgumentList $argsRender -PassThru -RedirectStandardOutput $renderLog
$sender = $null

function Write-QAPatternDiagnostics([string]$Reason) {
    $parts = [Collections.Generic.List[string]]::new()
    $parts.Add((Get-Date).ToUniversalTime().ToString('o') + " DIAGNOSTIC $Reason")
    $parts.Add("RENDER_LOG=$renderLog")
    $parts.Add("SENDER_LOG=$probeLog")
    foreach ($path in @(
            $renderLog,
            $probeLog,
            ($probeLog + '.stdout'))) {
        $parts.Add("===== $path")
        if (Test-Path -LiteralPath $path -PathType Leaf) {
            $parts.Add((Get-Content -LiteralPath $path -Tail 160 -ErrorAction SilentlyContinue) -join [Environment]::NewLine)
        } else {
            $parts.Add('<missing>')
        }
    }
    if ($sender) {
        $parts.Add("SENDER_PID=$($sender.Id) HAS_EXITED=$($sender.HasExited)")
        $processes = @(Get-CimInstance Win32_Process | Where-Object {
            $_.ProcessId -eq $sender.Id -or
            $_.ParentProcessId -eq $sender.Id -or
            $_.Name -match '^(QAPatternSwapchain|gst-launch-1\.0|fpsdisplaysink|powershell)\.exe$'
        })
        foreach ($process in $processes) {
            $parts.Add(
                "PROCESS PID=$($process.ProcessId) PPID=$($process.ParentProcessId) " +
                "NAME=$($process.Name) SESSION=$($process.SessionId) " +
                "COMMAND=$($process.CommandLine)")
        }
    }
    Add-Content -LiteralPath $diagnosticLog -Value ($parts -join [Environment]::NewLine) -Encoding UTF8
}

try {
    if ($LocalDxgi) {
        Start-Sleep -Seconds 3
        if ($renderer.HasExited) { throw 'The Direct3D test renderer exited.' }
        # DXGI exercises the local display only. Output is discarded inside the guest.
        $dxgi = @('-v','d3d11screencapturesrc','capture-api=dxgi','monitor-index=0','num-buffers=180','!',
            'video/x-raw(memory:D3D11Memory),framerate=60/1','!','fpsdisplaysink',
            'video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000')
        $dxgiLog = Join-Path $env:TEMP 'cloudgaming-direct3d-dxgi.log'
        $dxgiError = Join-Path $env:TEMP 'cloudgaming-direct3d-dxgi.stderr'
        $sender = Start-Process $gst -ArgumentList $dxgi -PassThru -RedirectStandardOutput $dxgiLog -RedirectStandardError $dxgiError
        $null = $sender.Handle
        if (-not $sender.WaitForExit(25000)) { throw 'Local DXGI capture deadline exceeded.' }
        exit $sender.ExitCode
    }
    for ($i=0; $i -lt 60; $i++) {
        $renderer.Refresh()
        if ($renderer.HasExited) { throw 'Direct3D renderer exited.' }
        if ($renderer.MainWindowHandle -ne [IntPtr]::Zero -and $renderer.MainWindowTitle -match 'Direct3D|D3D11') { break }
        Start-Sleep -Milliseconds 250
    }
    if ($renderer.MainWindowHandle -eq [IntPtr]::Zero -or $renderer.MainWindowTitle -notmatch 'Direct3D|D3D11') {
        "Direct3D window was not selected. Process title: $($renderer.MainWindowTitle)" | Add-Content $renderLog
        throw 'Expected the Direct3D test window.'
    }
    Add-Type -AssemblyName System.Windows.Forms
    $display = if ($directSource) {
        [Windows.Forms.Screen]::PrimaryScreen
    } else {
        [Windows.Forms.Screen]::AllScreens | Where-Object {
            $_.Bounds.Width -eq $Width -and $_.Bounds.Height -eq $Height
        } | Select-Object -First 1
    }
    if ($display) {
        Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QAWindowPlacement {
    [StructLayout(LayoutKind.Sequential)]
    public struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")]
    public static extern bool GetClientRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")]
    public static extern int GetWindowLong(IntPtr window, int index);
    [DllImport("user32.dll")]
    public static extern int SetWindowLong(IntPtr window, int index, int value);
    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool SetWindowPos(IntPtr window, IntPtr insertAfter, int x, int y,
        int width, int height, uint flags);
    public static bool PlaceClient(IntPtr window, int x, int y, int width, int height) {
        const int styleIndex = -16;
        const int remove = 0x00CE0000; // caption, thick frame, system/min/max boxes
        SetWindowLong(window, styleIndex, GetWindowLong(window, styleIndex) & ~remove);
        return SetWindowPos(window, IntPtr.Zero, x, y, width, height,
            0x0010 | 0x0020 | 0x0040);
    }
}
'@
        $area = $display.WorkingArea
        $windowWidth = if ($directSource) { $area.Width } else { $Width }
        $windowHeight = if ($directSource) { $area.Height } else { $Height }
        if (-not [QAWindowPlacement]::PlaceClient($renderer.MainWindowHandle,
            $area.X, $area.Y, $windowWidth, $windowHeight)) {
            throw "Could not place the test window on the $($Width)x$($Height) output."
        }
        Start-Sleep -Seconds 2
        $renderer.Refresh()
        $displayInventory = @(Get-CimInstance Win32_VideoController | ForEach-Object {
            "name=$($_.Name) current=$($_.CurrentHorizontalResolution)x$($_.CurrentVerticalResolution)" +
            "@$($_.CurrentRefreshRate)Hz mode=$($_.VideoModeDescription)"
        }) -join '; '
        Add-Content -LiteralPath $diagnosticLog -Value (
            (Get-Date).ToUniversalTime().ToString('o') +
            " DISPLAY device=$($display.DeviceName) client=$($Width)x$($Height) " +
            $displayInventory) -Encoding UTF8
    } else {
        throw "No attached $($Width)x$($Height) display was enumerated."
    }
    $test = Join-Path $PSScriptRoot 'Test-QAWebRtc.ps1'
    $senderArgs = @(
        '-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned','-File',('"{0}"' -f $test),
        '-Endpoint',$Endpoint,'-PatternWindowPid',$renderer.Id,'-Direct3DPattern',
        '-SyntheticPattern','-AdapterIndex',$AdapterIndex,'-PilotDirectSender','-PilotDataChannel',
        '-PilotLowDelay','-PilotTrace','-PilotStun','-PilotVideoOnly','-PilotVideoKbps',$VideoKbps,
        '-PilotFecPercent',$FecPercent,'-PilotPlayoutMaxMs',$PlayoutMaxMs,
        '-PilotWidth',$Width,'-PilotHeight',$Height,
        '-DurationSeconds',$DurationSeconds)
    if ($IceMinPort -or $IceMaxPort) {
        $senderArgs += @('-IceMinPort',$IceMinPort,'-IceMaxPort',$IceMaxPort)
    }
    if ($directSource) {
        $senderArgs += '-SyntheticDirectSource'
    }
    $sender = Start-Process "$PSHOME\powershell.exe" -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput ($probeLog + '.stdout') `
        -RedirectStandardError $probeLog -ArgumentList $senderArgs
    $null=$sender.Handle
    # Keep the child alive for the complete session window. The browser ends
    # the lease normally; this deadline is only a safety bound.
    if (-not $sender.WaitForExit(($DurationSeconds + 120) * 1000)) {
        Write-QAPatternDiagnostics 'sender-timeout'
        throw 'Direct3D capture exceeded its deadline.'
    }
    $sender.Refresh()
    if ($sender.ExitCode -ne 0) {
        Write-QAPatternDiagnostics "sender-exit-$($sender.ExitCode)"
    }
    exit $sender.ExitCode
} finally {
    if (Test-Path -LiteralPath $renderLog -PathType Leaf) {
        Copy-Item -LiteralPath $renderLog -Destination (
            Join-Path $diagnosticDirectory 'direct3d-render.log') -Force
    }
    if ($sender -and -not $sender.HasExited) { Stop-Process -InputObject $sender -Force }
    if (-not $renderer.HasExited) { Stop-Process -InputObject $renderer -Force }
}
