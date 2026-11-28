# Local comparison only. Video buffers are discarded inside the guest.
param([switch]$GameplayCamera, [switch]$ResumePausedStory, [switch]$PreEncoder)
$ErrorActionPreference = 'Stop'
$report = Join-Path $env:TEMP 'cloudgaming-gta-capture-comparison.json'
trap {
    @{error=$_.Exception.Message} | ConvertTo-Json -Compress | Set-Content -LiteralPath $report
    exit 1
}
if (($ResumePausedStory -or $PreEncoder) -and !$GameplayCamera) { throw 'This comparison requires GameplayCamera.' }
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
if ($GameplayCamera) {
    Add-Type -Path (Join-Path $PSScriptRoot 'QAPilotSendInput.cs')
    if (![QAPilotInput]::Foreground($handle,$game[0].Id)) {
        $shell = New-Object -ComObject WScript.Shell
        $null = $shell.AppActivate($game[0].Id)
        $null = [QAPilotInput]::TryFocus($handle,$game[0].Id)
    }
    if (![QAPilotInput]::Foreground($handle,$game[0].Id)) { throw 'GTA must be in the foreground.' }
    if ($ResumePausedStory) {
        if (![QAPilotInput]::Keyboard(27,$true)) { throw 'GTA resume input was rejected.' }
        try { Start-Sleep -Milliseconds 160 }
        finally { $null = [QAPilotInput]::Keyboard(27,$false) }
        Start-Sleep -Milliseconds 1000
    }
}
$scenarios = if ($PreEncoder) {
    @(@{name='dxgi-local-nvenc';api='dxgi';target="monitor-handle=$($monitor.ToInt64())";d3d='d3d11';memory='D3D11Memory';oversample=$true})
} else {
    @(
        @{name='wgc-window';api='wgc';target="window-handle=$($handle.ToInt64())";d3d='d3d11';memory='D3D11Memory'},
        @{name='wgc-window-d3d12';api='wgc';target="window-handle=$($handle.ToInt64())";d3d='d3d12';memory='D3D12Memory'},
        @{name='wgc-monitor';api='wgc';target="monitor-handle=$($monitor.ToInt64())";d3d='d3d11';memory='D3D11Memory'},
        @{name='dxgi';api='dxgi';target="monitor-handle=$($monitor.ToInt64())";d3d='d3d11';memory='D3D11Memory'},
        @{name='dxgi-120-to-60';api='dxgi';target="monitor-handle=$($monitor.ToInt64())";d3d='d3d11';memory='D3D11Memory';oversample=$true}
    )
}
$results = foreach ($scenario in $scenarios) {
    $log = Join-Path $env:TEMP ('cloudgaming-gta-local-' + $scenario.name + '.log')
    $err = "$log.stderr"
    $argsList = @('-v',"$($scenario.d3d)screencapturesrc","capture-api=$($scenario.api)",$scenario.target,'!')
    if ($scenario.oversample) {
        $argsList += @("video/x-raw(memory:$($scenario.memory)),framerate=120/1",'!',
            'videorate','drop-only=true','!')
    }
    $argsList += @("video/x-raw(memory:$($scenario.memory)),framerate=60/1",'!',
        'tee','name=frames',
        'frames.','!','queue','!','fpsdisplaysink','video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000',
        'frames.','!','queue','max-size-buffers=2','leaky=downstream','!',"$($scenario.d3d)convert",'!',
        "video/x-raw(memory:$($scenario.memory)),format=BGRA,width=320,height=180",'!',"$($scenario.d3d)download",'!',
        'checksumsink','sync=false')
    if ($PreEncoder) {
        $argsList += @('frames.','!','identity','name=raw_in','silent=false',
            '!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream',
            '!','identity','name=raw_out','silent=false',
            '!','d3d11convert','!','video/x-raw(memory:D3D11Memory),format=NV12,width=1920,height=1080',
            '!','identity','name=nvenc_in','silent=false',
            '!','nvd3d11h264enc','preset=p3','bframes=0','rc-lookahead=0','gop-size=60','zerolatency=true',
            'bitrate=5000','rc-mode=cbr','vbv-buffer-size=350',
            '!','identity','name=nvenc_out','silent=false','!','fakesink','sync=false','async=false')
    }
    $options = @{FilePath=$gst;ArgumentList=$argsList;PassThru=$true;NoNewWindow=$true;
                 RedirectStandardOutput=$log;RedirectStandardError=$err}
    $p = Start-Process @options
    $cameraEvents = 0
    try {
        if ($PreEncoder) {
            $warmup = [Diagnostics.Stopwatch]::StartNew()
            while (!$p.HasExited -and $warmup.Elapsed.TotalSeconds -lt 22) {
                if (Select-String -LiteralPath $log -Pattern '/GstIdentity:raw_in: last-message = chain' -Quiet) { break }
                Start-Sleep -Milliseconds 200
            }
        }
        if ($GameplayCamera) {
            $clock = [Diagnostics.Stopwatch]::StartNew()
            while (!$p.HasExited -and $clock.ElapsedMilliseconds -lt 10000) {
                if (![QAPilotInput]::Foreground($handle,$game[0].Id)) { throw 'GTA lost foreground during comparison.' }
                $delta = if ([Math]::Floor($clock.Elapsed.TotalSeconds / 2) % 2 -eq 0) { 18 } else { -18 }
                if ([QAPilotInput]::Pointer($delta,0,1)) { $cameraEvents++ }
                Start-Sleep -Milliseconds 35
            }
        } else {
            $null = $p.WaitForExit(10000)
        }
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
    $frames = @(Get-Content -LiteralPath $log | ForEach-Object {
        if ($_ -match '^\s*([\d:.]+)\s+([a-f0-9]{40})\s*$') {
            @{pts=[TimeSpan]::Parse($Matches[1].Substring(0, [Math]::Min(15, $Matches[1].Length)),
                [Globalization.CultureInfo]::InvariantCulture).TotalMilliseconds; hash=$Matches[2]}
        }
    })
    $changes = 0
    $previous = $frames | Select-Object -First 1
    $intervals = @(for ($i=1; $i -lt $frames.Count; $i++) {
        if ($frames[$i].hash -ne $previous.hash) {
            $changes++
            $frames[$i].pts - $previous.pts
            $previous = $frames[$i]
        }
    }) | Sort-Object
    $duration = if ($frames.Count -gt 1) { $frames[-1].pts - $frames[0].pts } else { 0 }
    $stageCounts = @{}
    if ($PreEncoder) {
        foreach ($stage in 'raw_in','raw_out','nvenc_in','nvenc_out') {
            $hits = @(Select-String -LiteralPath $log -Pattern "/GstIdentity:${stage}: last-message = chain")
            $stageCounts[$stage] = $hits.Count
        }
        if (!$stageCounts.raw_in) {
            throw "Local encoder pipeline produced no samples. $(Get-Content -LiteralPath $err -Tail 6)"
        }
    }
    @{api=$scenario.name;source=$scenario.target.Split('=')[0];exit=$exit;rates=$rates;stages=$stageCounts;
      sampled_frames=$frames.Count;consecutive_changes=$changes;camera_events=$cameraEvents;
      distinct_fps=if($duration -gt 0){[Math]::Round(1000*$changes/$duration,2)}else{$null};
      distinct_gap_p99_ms=if($changes){$intervals[[int][Math]::Floor(($changes-1)*.99)]}else{$null};
      errors=if($ended -and $exit -ne 0){@(Get-Content -LiteralPath $err -Tail 4)}else{@()}}
}
@{monitor=$screen.DeviceName; width=$screen.Bounds.Width; height=$screen.Bounds.Height;
  screen_count=$screens.Count;results=@($results)} | ConvertTo-Json -Depth 5 -Compress |
  Set-Content -LiteralPath $report
