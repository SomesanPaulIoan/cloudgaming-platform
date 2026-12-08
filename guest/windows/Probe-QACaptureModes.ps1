# Compare bounded native capture modes against the active dynamic test window.
[CmdletBinding()]
param(
    [ValidateRange(1, 30)][int]$FrameCount = 8,
    [ValidateRange(5, 30)][int]$TimeoutSeconds = 12,
    [ValidateRange(0, 15)][int]$AdapterIndex = 0
)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class QACaptureMonitor {
    [DllImport("user32.dll")]
    public static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);
}
'@
$root = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64','Machine')
if (!$root) { $root = 'C:\gstreamer\1.0\msvc_x86_64' }
$gst = Join-Path $root 'bin\gst-launch-1.0.exe'
$outputDirectory = 'C:\ProgramData\CloudGamingPatternQA\capture-modes'
$null = [IO.Directory]::CreateDirectory($outputDirectory)
$reportPath = Join-Path $outputDirectory 'report.json'
$report = [ordered]@{
    started_at = [DateTime]::UtcNow.ToString('o')
    frame_count = $FrameCount
    scenarios = @()
}

$renderer = @(Get-Process -Name gst-launch-1.0 -ErrorAction SilentlyContinue |
    Where-Object {$_.MainWindowHandle -ne [IntPtr]::Zero -and
                  $_.MainWindowTitle -match 'Direct3D|D3D11'} |
    Sort-Object StartTime | Select-Object -First 1)
if ($renderer.Count -ne 1) {
    $report.error = "Expected one active Direct3D renderer, found $($renderer.Count)."
    $report | ConvertTo-Json -Depth 6 -Compress | Set-Content -LiteralPath $reportPath -Encoding UTF8
    Get-Content -LiteralPath $reportPath -Raw
    exit 1
}
$window = $renderer[0].MainWindowHandle
$monitor = [QACaptureMonitor]::MonitorFromWindow($window, 0)
if ($window -eq [IntPtr]::Zero -or $monitor -eq [IntPtr]::Zero) {
    $report.error = 'The renderer window or monitor handle could not be resolved.'
    $report | ConvertTo-Json -Depth 6 -Compress | Set-Content -LiteralPath $reportPath -Encoding UTF8
    Get-Content -LiteralPath $reportPath -Raw
    exit 1
}
$report.renderer_pid = $renderer[0].Id
$report.renderer_title = $renderer[0].MainWindowTitle
$report.window_handle = $window.ToInt64()
$report.monitor_handle = $monitor.ToInt64()

$targets = [ordered]@{
    'wgc-window' = @('capture-api=wgc', "window-handle=$($window.ToInt64())", 'show-cursor=true')
    'wgc-window-client' = @('capture-api=wgc', "window-handle=$($window.ToInt64())",
        'window-capture-mode=client', 'show-cursor=true')
    'wgc-monitor' = @('capture-api=wgc', "monitor-handle=$($monitor.ToInt64())", 'show-cursor=true')
    'wgc-monitor-adapter' = @('capture-api=wgc', "adapter=$AdapterIndex",
        "monitor-handle=$($monitor.ToInt64())", 'show-cursor=true')
    'dxgi-monitor' = @('capture-api=dxgi', "monitor-handle=$($monitor.ToInt64())", 'show-cursor=true')
    'dxgi-monitor-index' = @('capture-api=dxgi', 'monitor-index=0', 'show-cursor=true')
}

foreach ($entry in $targets.GetEnumerator()) {
    $name = $entry.Key
    $stdout = Join-Path $outputDirectory "$name.log"
    $stderr = Join-Path $outputDirectory "$name.stderr"
    $arguments = @('-e', 'd3d11screencapturesrc') + $entry.Value + @(
        "num-buffers=$FrameCount", '!',
        'video/x-raw(memory:D3D11Memory),width=2560,height=1440,framerate=60/1', '!',
        'fpsdisplaysink', 'video-sink=fakesink', 'text-overlay=false',
        'sync=false', 'fps-update-interval=1000'
    )
    $started = Get-Date
    $process = Start-Process -FilePath $gst -ArgumentList $arguments -PassThru `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    $null = $process.Handle
    $timedOut = !$process.WaitForExit($TimeoutSeconds * 1000)
    if ($timedOut) {
        Stop-Process -InputObject $process -Force
        $process.WaitForExit()
    }
    $out = @(Get-Content -LiteralPath $stdout -Tail 30 -ErrorAction SilentlyContinue)
    $err = @(Get-Content -LiteralPath $stderr -Tail 30 -ErrorAction SilentlyContinue)
    $match = [regex]::Matches(($out -join "`n"), 'rendered: (\d+)') |
        Select-Object -Last 1
    $rendered = if ($match) { [int]$match.Groups[1].Value } else { 0 }
    $report.scenarios += [ordered]@{
        name = $name
        arguments = $entry.Value
        timed_out = $timedOut
        exit_code = if ($timedOut) { $null } else { $process.ExitCode }
        elapsed_seconds = [Math]::Round(((Get-Date) - $started).TotalSeconds, 3)
        rendered = $rendered
        stdout_tail = $out
        stderr_tail = $err
    }
}
$report.finished_at = [DateTime]::UtcNow.ToString('o')
$report | ConvertTo-Json -Depth 8 -Compress | Set-Content -LiteralPath $reportPath -Encoding UTF8
Get-Content -LiteralPath $reportPath -Raw
if (!($report.scenarios | Where-Object rendered -gt 0)) { exit 1 }
