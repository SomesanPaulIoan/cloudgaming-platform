# Local comparison only. Video buffers are discarded inside the guest.
$ErrorActionPreference = 'Stop'
$dir = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64','Machine')
$gst = Join-Path $dir 'bin\gst-launch-1.0.exe'
. (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
$exe = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
$session = (Get-Process -Id $PID).SessionId
$game = @(Get-Process GTA5_Enhanced -ErrorAction SilentlyContinue | Where-Object {
    $_.SessionId -eq $session -and $_.MainWindowHandle -ne [IntPtr]::Zero -and
    [QAGameImage]::Path($_.Id) -eq $exe
})
if ($session -eq 0 -or $game.Count -ne 1) { throw 'The verified GTA window is unavailable.' }
Add-Type -AssemblyName System.Windows.Forms
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QACaptureMonitor {
    [DllImport("user32.dll")] public static extern IntPtr MonitorFromWindow(IntPtr hwnd, uint flags);
}
'@
$handle = $game[0].MainWindowHandle
$screen = [Windows.Forms.Screen]::FromHandle($handle)
$screens = @([Windows.Forms.Screen]::AllScreens)
$monitor = [QACaptureMonitor]::MonitorFromWindow($handle, 0)
if ($monitor -eq [IntPtr]::Zero) { throw 'GTA monitor not found.' }
$results = foreach ($scenario in @(
    @{name='wgc-window';api='wgc';target="window-handle=$($handle.ToInt64())"},
    @{name='wgc-monitor';api='wgc';target="monitor-handle=$($monitor.ToInt64())"},
    @{name='dxgi';api='dxgi';target="monitor-handle=$($monitor.ToInt64())"}
)) {
    $log = Join-Path $env:TEMP ('cloudgaming-gta-local-' + $scenario.name + '.log')
    $err = "$log.stderr"
    $argsList = @('-v','d3d11screencapturesrc',"capture-api=$($scenario.api)",$scenario.target,
        '!', 'video/x-raw(memory:D3D11Memory),framerate=60/1','!',
        'tee','name=frames',
        'frames.','!','queue','!','fpsdisplaysink','video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000',
        'frames.','!','queue','max-size-buffers=2','leaky=downstream','!','d3d11convert','!',
        'video/x-raw(memory:D3D11Memory),format=BGRA,width=320,height=180','!','d3d11download','!',
        'checksumsink','sync=false')
    $options = @{FilePath=$gst;ArgumentList=$argsList;PassThru=$true;NoNewWindow=$true;
                 RedirectStandardOutput=$log;RedirectStandardError=$err}
    $p = Start-Process @options
    try {
        $p.WaitForExit(10000) | Out-Null
        $ended = $p.HasExited
        $exit = if ($ended) {$p.ExitCode} else {$null}
    } finally {
        if (!$p.HasExited) { Stop-Process -InputObject $p -Force; $p.WaitForExit() }
    }
    $rates = @(Select-String -LiteralPath $log -Pattern 'rendered: (\d+), dropped: (\d+), current: ([\d.]+), average: ([\d.]+)' |
        ForEach-Object {
            $g=$_.Matches[0].Groups
            @{frames=[int]$g[1].Value; dropped=[int]$g[2].Value; fps=[double]$g[3].Value; mean=[double]$g[4].Value}
        })
    $hashes = @(Get-Content -LiteralPath $log | ForEach-Object {
        if ($_ -match '^\s*[\d:.]+\s+([a-f0-9]{40})\s*$') { $Matches[1] }
    })
    $changes = 0
    for ($i=1; $i -lt $hashes.Count; $i++) { if ($hashes[$i] -ne $hashes[$i-1]) { $changes++ } }
    @{api=$scenario.name;source=$scenario.target.Split('=')[0];exit=$exit;rates=$rates;
      sampled_frames=$hashes.Count;consecutive_changes=$changes;
      errors=if($ended -and $exit -ne 0){@(Get-Content -LiteralPath $err -Tail 4)}else{@()}}
}
@{monitor=$screen.DeviceName; width=$screen.Bounds.Width; height=$screen.Bounds.Height;
  screen_count=$screens.Count;results=@($results)} | ConvertTo-Json -Depth 5 -Compress |
  Set-Content -LiteralPath (Join-Path $env:TEMP 'cloudgaming-gta-capture-comparison.json')
