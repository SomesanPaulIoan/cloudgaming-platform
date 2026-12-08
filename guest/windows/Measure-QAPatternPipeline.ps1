# Native 1440p dynamic render/capture/NVENC probe for one isolated Windows seat.
[CmdletBinding()]
param(
    [ValidateSet(1920, 2560)][int]$Width = 2560,
    [ValidateSet(1080, 1440)][int]$Height = 1440,
    [ValidateRange(15, 90)][int]$DurationSeconds = 45,
    [ValidateRange(-1, 15)][int]$AdapterIndex = -1
)
$ErrorActionPreference = 'Stop'
$reportPath = 'C:\ProgramData\CloudGamingPatternQA\report.json'
$result = [ordered]@{
    started_at = [DateTime]::UtcNow.ToString('o')
    width = $Width
    height = $Height
    duration_seconds = $DurationSeconds
    adapter_index = $AdapterIndex
}
function Write-Report {
    $result.finished_at = [DateTime]::UtcNow.ToString('o')
    $result | ConvertTo-Json -Depth 6 -Compress |
        Set-Content -LiteralPath $reportPath -Encoding UTF8
}
function Last-Fps([string]$Path, [string]$Name) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    $match = Select-String -LiteralPath $Path -Pattern 'rendered: (\d+), dropped: (\d+), current: ([\d.]+), average: ([\d.]+)' |
        Select-Object -Last 1
    if (!$match) { return $null }
    [ordered]@{
        name = $Name
        rendered = [int]$match.Matches[0].Groups[1].Value
        dropped = [int]$match.Matches[0].Groups[2].Value
        current = [double]$match.Matches[0].Groups[3].Value
        average = [double]$match.Matches[0].Groups[4].Value
    }
}
$renderer = $null
$capture = $null
try {
    if (($Width -eq 1920 -and $Height -ne 1080) -or
        ($Width -eq 2560 -and $Height -ne 1440)) {
        throw 'Unsupported native display mode.'
    }
    $root = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64','Machine')
    if (!$root) { $root = 'C:\gstreamer\1.0\msvc_x86_64' }
    $gst = Join-Path $root 'bin\gst-launch-1.0.exe'
    if (!(Test-Path -LiteralPath $gst -PathType Leaf)) { throw 'Trusted GStreamer is unavailable.' }

    # This probe needs the complete D3D11 inventory. A topology-only result
    # intentionally leaves the D3D11 status unset.
    & (Join-Path $PSScriptRoot 'Test-QAGraphics.ps1')
    $inventory = Join-Path $env:TEMP 'cloudgaming-qa-graphics.json'
    $adapters = @(Get-Content -Raw -LiteralPath $inventory | ConvertFrom-Json)
    $adapters = @($adapters | ForEach-Object {
        if ($_.PSObject.Properties.Name -contains 'value') { $_.value } else { $_ }
    })
    $result.adapters = $adapters
    $nvidia = @($adapters | Where-Object {
        $_.Vendor -eq 4318 -and !$_.Software -and $_.D3D11 -eq '0x00000000'
    } | Sort-Object Index)
    if (!$nvidia.Count) { throw 'No hardware NVIDIA D3D11 render adapter is available.' }
    if ($AdapterIndex -lt 0) { $AdapterIndex = [int]$nvidia[0].Index }
    if ($AdapterIndex -notin @($nvidia.Index)) {
        throw 'The requested adapter is not a verified NVIDIA D3D11 device.'
    }
    $result.adapter_index = $AdapterIndex
    $result.adapter_name = [string]$nvidia[0].Name

    $frameCount = $DurationSeconds * 60
    $rendererLog = Join-Path $env:TEMP 'cloudgaming-pattern-renderer.log'
    $rendererError = Join-Path $env:TEMP 'cloudgaming-pattern-renderer.stderr'
    $captureLog = Join-Path $env:TEMP 'cloudgaming-pattern-capture.log'
    $captureError = Join-Path $env:TEMP 'cloudgaming-pattern-capture.stderr'
    foreach ($path in @($rendererLog, $rendererError, $captureLog, $captureError, $reportPath)) {
        Remove-Item -LiteralPath $path -ErrorAction SilentlyContinue
    }

    $renderArgs = @(
        '-e', 'videotestsrc', "num-buffers=$frameCount", 'is-live=true', 'pattern=ball', '!',
        "video/x-raw,format=BGRA,width=$Width,height=$Height,framerate=60/1", '!', 'd3d11upload', '!',
        'fpsdisplaysink', 'name=render_rate', 'text-overlay=false',
        "video-sink=`"d3d11videosink adapter=$AdapterIndex`"",
        'sync=true', 'fps-update-interval=1000'
    )
    $renderer = Start-Process -FilePath $gst -ArgumentList $renderArgs -PassThru `
        -RedirectStandardOutput $rendererLog -RedirectStandardError $rendererError
    $null = $renderer.Handle
    for ($attempt = 0; $attempt -lt 80; $attempt++) {
        $renderer.Refresh()
        if ($renderer.HasExited) {
            throw 'The dynamic pattern renderer exited before presenting a window.'
        }
        if ($renderer.MainWindowHandle -ne [IntPtr]::Zero -and
            $renderer.MainWindowTitle -match 'Direct3D|D3D11') {
            break
        }
        Start-Sleep -Milliseconds 250
    }
    if ($renderer.MainWindowHandle -eq [IntPtr]::Zero) {
        throw 'The dynamic pattern window was not created.'
    }

    Add-Type -AssemblyName System.Windows.Forms
    Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QAPatternWindow {
    [StructLayout(LayoutKind.Sequential)]
    public struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll", SetLastError=true)]
    public static extern bool SetWindowPos(IntPtr window, IntPtr after,
        int x, int y, int width, int height, uint flags);
    [DllImport("user32.dll")] public static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
}
'@
    $screen = [Windows.Forms.Screen]::AllScreens | Where-Object {
        $_.Bounds.Width -eq $Width -and $_.Bounds.Height -eq $Height
    } | Select-Object -First 1
    if (!$screen) { throw "No attached $($Width)x$($Height) display was enumerated." }
    $result.display = $screen.DeviceName
    $bounds = $screen.Bounds
    if (![QAPatternWindow]::SetWindowPos($renderer.MainWindowHandle, [IntPtr]::Zero,
        $bounds.X, $bounds.Y, $bounds.Width, $bounds.Height, 0x0040)) {
        throw 'The pattern window could not be placed on the native display.'
    }
    $null = [QAPatternWindow]::SetForegroundWindow($renderer.MainWindowHandle)
    Start-Sleep -Milliseconds 750
    $renderer.Refresh()
    $monitor = [QAPatternWindow]::MonitorFromWindow($renderer.MainWindowHandle, 0)
    if ($monitor -eq [IntPtr]::Zero) { throw 'The pattern monitor could not be identified.' }
    $result.monitor_handle = $monitor.ToInt64()

    $captureArgs = @(
        '-e', 'd3d11screencapturesrc', 'capture-api=wgc', "adapter=$AdapterIndex",
        "monitor-handle=$($monitor.ToInt64())", 'show-cursor=true', "num-buffers=$frameCount", '!',
        "video/x-raw(memory:D3D11Memory),width=$Width,height=$Height,framerate=60/1", '!',
        'tee', 'name=frames',
        'frames.', '!', 'queue', 'max-size-buffers=2', 'leaky=downstream', '!',
        'fpsdisplaysink', 'name=capture_rate', 'video-sink=fakesink',
        'text-overlay=false', 'sync=false', 'fps-update-interval=1000',
        'frames.', '!', 'queue', 'max-size-buffers=2', 'leaky=downstream', '!',
        'd3d11convert', '!',
        "video/x-raw(memory:D3D11Memory),format=NV12,width=$Width,height=$Height,framerate=60/1", '!',
        'identity', 'name=nvenc_in', 'silent=false', '!',
        'nvd3d11h264enc', 'name=pilot_nvenc', 'preset=p3', 'bframes=0',
        'rc-lookahead=0', 'gop-size=60', 'zerolatency=true',
        'bitrate=25000', 'rc-mode=cbr', 'vbv-buffer-size=350', '!',
        'h264parse', 'config-interval=-1', '!',
        'fpsdisplaysink', 'name=encode_rate', 'video-sink=fakesink',
        'text-overlay=false', 'sync=false', 'fps-update-interval=1000'
    )
    $capture = Start-Process -FilePath $gst -ArgumentList $captureArgs -PassThru `
        -RedirectStandardOutput $captureLog -RedirectStandardError $captureError
    $null = $capture.Handle
    if (!$capture.WaitForExit(($DurationSeconds + 30) * 1000)) {
        throw 'The dynamic capture/encode probe exceeded its deadline.'
    }
    $result.capture_exit = $capture.ExitCode
    $result.renderer = Last-Fps $rendererLog 'renderer'
    $result.capture = Last-Fps $captureLog 'capture'
    $result.encode = Last-Fps $captureLog 'encode'
    if ($capture.ExitCode -ne 0) {
        $result.error = ((Get-Content -LiteralPath $captureError -Tail 12) -join ' ').Trim()
    }
    if ($renderer.WaitForExit(10000)) {
        $result.renderer_exit = $renderer.ExitCode
    } else {
        $result.renderer_exit = $null
    }
    $result.nvenc_chain_samples = @(
        Select-String -LiteralPath $captureLog -Pattern '/GstIdentity:nvenc_in: last-message = chain'
    ).Count
    if (!$result.capture -or !$result.encode -or $result.capture_exit -ne 0) {
        throw 'The dynamic pipeline did not produce verified capture and encode receipts.'
    }
    Write-Report
    Get-Content -LiteralPath $reportPath -Raw
} catch {
    $result.error = $_.Exception.Message
    Write-Report
    Get-Content -LiteralPath $reportPath -Raw
    exit 1
} finally {
    if ($capture -and !$capture.HasExited) { Stop-Process -InputObject $capture -Force }
    if ($renderer -and !$renderer.HasExited) { Stop-Process -InputObject $renderer -Force }
}
