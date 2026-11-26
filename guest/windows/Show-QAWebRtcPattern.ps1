# Runs in the interactive QA user's session. Never used in a customer session.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[a-zA-Z0-9_-]{32}/whip$')]
    [string]$Endpoint
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore, PresentationFramework, WindowsBase
$window = [Windows.Window]::new()
$window.Title = 'CloudGaming WGC test pattern'
$window.Width = 1024
$window.Height = 768
$window.WindowStartupLocation = 'CenterScreen'
$canvas = [Windows.Controls.Canvas]::new()
$canvas.Background = [Windows.Media.SolidColorBrush]::new([Windows.Media.Color]::FromRgb(26,46,80))
$marker = [Windows.Shapes.Rectangle]::new()
$marker.Width = 190
$marker.Height = 90
$marker.Fill = [Windows.Media.Brushes]::Cyan
[Windows.Controls.Canvas]::SetTop($marker, 300)
[void]$canvas.Children.Add($marker)
$window.Content = $canvas
$clock = [Diagnostics.Stopwatch]::StartNew()
$samples = [Collections.Generic.List[double]]::new()
$script:previousRender = $null
$script:process = $null
$handler = {
    param($sender, $eventArgs)
    $time = $eventArgs.RenderingTime.TotalMilliseconds
    if ($script:previousRender -ne $null -and $time -gt $script:previousRender) {
        $samples.Add($time - $script:previousRender)
    }
    $script:previousRender = $time
    [Windows.Controls.Canvas]::SetLeft($marker, 30 + 280 * (1 + [Math]::Sin($clock.Elapsed.TotalSeconds * 2)))
    if ($clock.Elapsed.TotalSeconds -gt 100 -or ($script:process -and $script:process.HasExited)) { $window.Close() }
}
$window.Add_ContentRendered({
    if ($script:process) { return }
    $sender = Join-Path $PSScriptRoot 'Test-QAWebRtc.ps1'
    $errorLog = Join-Path $env:TEMP 'cloudgaming-wgc-outer.stderr'
    $script:process = Start-Process "$PSHOME\powershell.exe" -WindowStyle Hidden -PassThru -RedirectStandardError $errorLog -ArgumentList @(
        '-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned','-File',('"{0}"' -f $sender),
        '-Endpoint',$Endpoint,'-PatternWindowPid',$PID)
    $null = $script:process.Handle
})
[Windows.Media.CompositionTarget]::add_Rendering($handler)
try {
    [void]$window.ShowDialog()
    if ($script:process -and $script:process.HasExited) { exit $script:process.ExitCode }
} finally {
    [Windows.Media.CompositionTarget]::remove_Rendering($handler)
    if ($samples.Count) {
        $ordered = @($samples | Sort-Object)
        $index = [int][Math]::Min($ordered.Count - 1, [Math]::Floor($ordered.Count * 0.99))
        $total = ($samples | Measure-Object -Sum).Sum
        @{frames=$samples.Count;source_fps=[Math]::Round(1000*$samples.Count/$total,2);
          source_p99_ms=[Math]::Round($ordered[$index],2);source_gaps_above_50ms=@($samples | Where-Object {$_ -gt 50}).Count} |
           ConvertTo-Json -Compress | Set-Content (Join-Path $env:TEMP 'cloudgaming-wgc-render.json')
    }
    if ($script:process -and -not $script:process.HasExited) {
        $null = $script:process.WaitForExit(5000)
        if (-not $script:process.HasExited) { Stop-Process -InputObject $script:process -Force }
    }
}
