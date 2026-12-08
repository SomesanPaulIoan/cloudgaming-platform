# Qualify WGC against an application-owned Direct3D11 flip-model swapchain.
[CmdletBinding()]
param(
    [ValidateSet(1920, 2560)][int]$Width = 2560,
    [ValidateSet(1080, 1440)][int]$Height = 1440,
    [ValidateRange(10, 120)][int]$DurationSeconds = 30,
    [ValidateSet('wgc-window', 'wgc-monitor', 'dxgi-monitor', 'gdi-monitor', 'dx9-monitor')]
    [string[]]$Modes = @('wgc-window', 'wgc-monitor', 'dxgi-monitor')
)
$ErrorActionPreference = 'Stop'
if (($Width -eq 1920 -and $Height -ne 1080) -or
    ($Width -eq 2560 -and $Height -ne 1440)) {
    throw 'Unsupported native display mode.'
}

$qaRoot = 'C:\ProgramData\CloudGamingPatternQA'
$outputDirectory = Join-Path $qaRoot 'native-capture'
$null = [IO.Directory]::CreateDirectory($outputDirectory)
$source = Join-Path $qaRoot 'QAPatternSwapchain.cpp'
$executable = Join-Path $outputDirectory 'QAPatternSwapchain.exe'
$compiler = 'C:\msys64\ucrt64\bin\g++.exe'
$runtimeBin = 'C:\msys64\ucrt64\bin'
if (!(Test-Path -LiteralPath $source -PathType Leaf) -or
    !(Test-Path -LiteralPath $compiler -PathType Leaf)) {
    throw 'The reviewed native pattern source or compiler is unavailable.'
}
$env:PATH = $runtimeBin + ';' + $env:PATH
if (!(Test-Path -LiteralPath $executable -PathType Leaf) -or
    (Get-Item -LiteralPath $source).LastWriteTimeUtc -gt
        (Get-Item -LiteralPath $executable).LastWriteTimeUtc) {
    & $compiler -std=c++20 -O2 -municode -mwindows $source -o $executable `
        '-ld3d11' '-ldxgi' '-ldwmapi'
    if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $executable -PathType Leaf)) {
        throw 'The native Direct3D11 pattern did not compile.'
    }
}
$root = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64', 'Machine')
if (!$root) { $root = 'C:\Program Files\gstreamer\1.0\msvc_x86_64' }
$gst = Join-Path $root 'bin\gst-launch-1.0.exe'
$renderLog = Join-Path $outputDirectory 'native-renderer.log'
$renderError = Join-Path $outputDirectory 'native-renderer.stderr'
$reportPath = Join-Path $outputDirectory 'report.json'
$renderer = Start-Process -FilePath $executable `
    -ArgumentList @('--width', $Width, '--height', $Height,
        '--seconds', ($DurationSeconds + 45)) `
    -PassThru -RedirectStandardOutput $renderLog -RedirectStandardError $renderError
$null = $renderer.Handle

Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class QANativeCapture {
    [DllImport("user32.dll")]
    public static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);
    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")]
    public static extern bool GetClientRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")]
    public static extern bool GetWindowRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    public static extern int GetClassName(IntPtr window, StringBuilder name, int length);
    [StructLayout(LayoutKind.Sequential)]
    public struct Rect { public int Left, Top, Right, Bottom; }
}
'@
$report = [ordered]@{
    started_at = [DateTime]::UtcNow.ToString('o')
    width = $Width
    height = $Height
    modes = @()
}
try {
    for ($attempt = 0; $attempt -lt 80; $attempt++) {
        $renderer.Refresh()
        if ($renderer.HasExited) {
            throw 'The native swapchain renderer exited before presenting a window.'
        }
        if ($renderer.MainWindowHandle -ne [IntPtr]::Zero -and
            $renderer.MainWindowTitle -match 'Native Direct3D11 Pattern') {
            break
        }
        Start-Sleep -Milliseconds 100
    }
    if ($renderer.MainWindowHandle -eq [IntPtr]::Zero) {
        throw 'The native swapchain renderer window was not created.'
    }
    $window = $renderer.MainWindowHandle
    $monitor = [QANativeCapture]::MonitorFromWindow($window, 0)
    if ($monitor -eq [IntPtr]::Zero) {
        throw 'The native swapchain monitor could not be identified.'
    }
    $report.window_handle = $window.ToInt64()
    $report.monitor_handle = $monitor.ToInt64()
    $client = [QANativeCapture+Rect]::new()
    $outer = [QANativeCapture+Rect]::new()
    $className = [Text.StringBuilder]::new(256)
    $null = [QANativeCapture]::GetClientRect($window, [ref]$client)
    $null = [QANativeCapture]::GetWindowRect($window, [ref]$outer)
    $null = [QANativeCapture]::GetClassName($window, $className, $className.Capacity)
    $report.window = [ordered]@{
        visible = [QANativeCapture]::IsWindowVisible($window)
        class_name = $className.ToString()
        client_width = $client.Right - $client.Left
        client_height = $client.Bottom - $client.Top
        outer_left = $outer.Left
        outer_top = $outer.Top
        outer_width = $outer.Right - $outer.Left
        outer_height = $outer.Bottom - $outer.Top
    }
    Start-Sleep -Seconds 2

    foreach ($mode in $Modes) {
        $log = Join-Path $outputDirectory "$mode.log"
        $errorLog = Join-Path $outputDirectory "$mode.stderr"
        $capture = switch ($mode) {
            'wgc-window' {
                @('d3d11screencapturesrc', 'capture-api=wgc',
                    "window-handle=$($window.ToInt64())",
                    'window-capture-mode=client', 'show-cursor=false')
            }
            'wgc-monitor' {
                @('d3d11screencapturesrc', 'capture-api=wgc',
                    "monitor-handle=$($monitor.ToInt64())", 'show-cursor=false')
            }
            'dxgi-monitor' {
                @('d3d11screencapturesrc', 'capture-api=dxgi',
                    "monitor-handle=$($monitor.ToInt64())", 'show-cursor=false')
            }
            'gdi-monitor' {
                @('gdiscreencapsrc', 'monitor=0', 'cursor=false')
            }
            'dx9-monitor' {
                @('dx9screencapsrc', 'monitor=0', 'cursor=false')
            }
        }
        $caps = if ($mode -eq 'gdi-monitor') {
            "video/x-raw,format=BGR,width=$Width,height=$Height,framerate=60/1"
        } elseif ($mode -eq 'dx9-monitor') {
            'video/x-raw'
        } else {
            "video/x-raw(memory:D3D11Memory),width=$Width,height=$Height,framerate=60/1"
        }
        $arguments = @('-v') + $capture + @(
            '!', $caps,
            '!', 'queue', 'max-size-buffers=2', 'leaky=downstream',
            '!', 'identity', 'name=capture_trace', 'silent=false',
            '!', 'fpsdisplaysink', 'video-sink=fakesink',
            'text-overlay=false', 'sync=false', 'fps-update-interval=1000'
        )
        $env:GST_DEBUG = '3'
        $started = Get-Date
        $process = Start-Process -FilePath $gst -ArgumentList $arguments -PassThru `
            -RedirectStandardOutput $log -RedirectStandardError $errorLog
        $null = $process.Handle
        $timedOut = !$process.WaitForExit($DurationSeconds * 1000)
        if ($timedOut) {
            Stop-Process -InputObject $process -Force
            $process.WaitForExit()
        }
        $stdout = @(Get-Content -LiteralPath $log -ErrorAction SilentlyContinue)
        $match = [regex]::Matches(($stdout -join "`n"),
            'rendered: (\d+), dropped: (\d+), current: ([\d.]+), average: ([\d.]+)') |
            Select-Object -Last 1
        $report.modes += [ordered]@{
            mode = $mode
            timed_out = $timedOut
            exit_code = if ($timedOut) { $null } else { $process.ExitCode }
            elapsed_seconds = [Math]::Round(((Get-Date) - $started).TotalSeconds, 3)
            rendered = if ($match) { [int]$match.Groups[1].Value } else { 0 }
            dropped = if ($match) { [int]$match.Groups[2].Value } else { $null }
            current_fps = if ($match) { [double]$match.Groups[3].Value } else { $null }
            average_fps = if ($match) { [double]$match.Groups[4].Value } else { $null }
            stdout_tail = @(Get-Content -LiteralPath $log -Tail 40 -ErrorAction SilentlyContinue |
                ForEach-Object { [string]$_ })
            stderr_tail = @(Get-Content -LiteralPath $errorLog -Tail 20 -ErrorAction SilentlyContinue)
        }
    }
    $renderer.Refresh()
    $report.renderer_exited = $renderer.HasExited
    $report.renderer_log = @(Get-Content -LiteralPath $renderLog -Tail 20 -ErrorAction SilentlyContinue)
    $report.finished_at = [DateTime]::UtcNow.ToString('o')
    $report | ConvertTo-Json -Depth 6 -Compress |
        Set-Content -LiteralPath $reportPath -Encoding UTF8
    Get-Content -LiteralPath $reportPath -Raw
} finally {
    if (!$renderer.HasExited) {
        Stop-Process -InputObject $renderer -Force
    }
}
