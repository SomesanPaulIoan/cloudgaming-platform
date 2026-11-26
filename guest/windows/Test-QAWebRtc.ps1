# Streams a generated diagnostic pattern and test tone from the Windows GPU, with no desktop capture.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[a-zA-Z0-9_-]{32}/whip$')]
    [string]$Endpoint,
    [ValidateRange(0,2147483647)][int]$PatternWindowPid = 0,
    [switch]$Direct3DPattern,
    [switch]$GtaEnhanced,
    [switch]$UseWindowAdapter,
    [switch]$PilotStun,
    [switch]$PilotLowDelay,
    [ValidateRange(-1,15)][int]$AdapterIndex = -1,
    [ValidateRange(90,600)][int]$DurationSeconds = 90
)
$ErrorActionPreference = 'Stop'
trap {
    if ($GtaEnhanced) {
        ($_.Exception.Message -replace '/[a-zA-Z0-9_-]{32}/','/[probe]/') |
            Set-Content -LiteralPath (Join-Path $env:TEMP 'cloudgaming-gta-probe.failure')
    }
    exit 1
}
$root = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64','Machine')
if (-not $root) { $root = 'C:\gstreamer\1.0\msvc_x86_64' }
$launch = Join-Path $root 'bin\gst-launch-1.0.exe'
$probeLog = Join-Path $env:ProgramData 'CloudGamingV2\webrtc-probe.stderr'
$source = @('videotestsrc','is-live=true','pattern=ball','!','video/x-raw,format=NV12,width=1920,height=1080,framerate=60/1','!','d3d11upload')
if ($GtaEnhanced) {
    . (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
    & (Join-Path $PSScriptRoot 'Test-QAGraphics.ps1')
    $inventory = Join-Path $env:TEMP 'cloudgaming-qa-graphics.json'
    $adapterInventory = Get-Content -Raw -LiteralPath $inventory | ConvertFrom-Json
    $nvidia = @($adapterInventory | Where-Object {
        $_.Vendor -eq 4318 -and ($_.Outputs | Where-Object {$_.Attached -and $_.Width -eq 1920 -and $_.Height -eq 1080})
    })
    if (-not $UseWindowAdapter) {
        if ($nvidia.Count -ne 1) { throw 'The required 1080p NVIDIA output is not verified.' }
        $AdapterIndex = [int]$nvidia[0].Index
    } elseif (-not ($adapterInventory.Outputs | Where-Object {
        $_.Attached -and $_.Width -eq 1920 -and $_.Height -eq 1080
    })) { throw 'No active 1080p output is verified.' }
    $game = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
    $window = @(Get-Process -Name GTA5_Enhanced -ErrorAction SilentlyContinue | Where-Object {
        [QAGameImage]::Path($_.Id) -eq $game -and $_.SessionId -eq (Get-Process -Id $PID).SessionId -and $_.MainWindowHandle
    })
    if ($window.Count -ne 1) { throw 'The GTA Enhanced window is unavailable.' }
    $PatternWindowPid = $window[0].Id
    $signature = Get-AuthenticodeSignature -LiteralPath $game
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Rockstar|Take-Two') {
        throw 'Unexpected GTA Enhanced executable signature.'
    }
    $hardwareLuids = @($adapterInventory | Where-Object {
        $_.Vendor -eq 4318 -and -not $_.Software
    } | ForEach-Object Luid)
    $hardwareSamples = 0
    for ($sample = 0; $sample -lt 5; $sample++) {
        $engines = @(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine |
            Where-Object {
                $_.Name -like "pid_${PatternWindowPid}_*" -and $_.Name -match 'engtype_3D$' -and
                $_.UtilizationPercentage -gt 0
            })
        $luids = @($engines | ForEach-Object {
            if ($_.Name -match 'luid_(0x[0-9a-f]+_0x[0-9a-f]+)') { $Matches[1] }
        })
        if ($luids | Where-Object { $_ -notin $hardwareLuids }) {
            throw 'GTA reported 3D activity on an unapproved adapter.'
        }
        if ($luids | Where-Object { $_ -in $hardwareLuids }) { $hardwareSamples++ }
        Start-Sleep -Milliseconds 600
    }
    if ($hardwareSamples -lt 3) { throw 'GTA hardware rendering is not yet confirmed.' }
    Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QAGtaWindow {
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    public static bool BelongsTo(IntPtr window, int process) {
        uint pid;
        return GetWindowThreadProcessId(window, out pid) != 0 && pid == (uint) process;
    }
}
'@
}
if ($PatternWindowPid) {
    $window = Get-Process -Id $PatternWindowPid
    $approved = if ($GtaEnhanced) { [QAGameImage]::Path($window.Id) -eq $game } elseif ($Direct3DPattern) {
        $window.Path -eq $launch -and $window.MainWindowTitle -match 'Direct3D|D3D11'
    } else { $window.MainWindowTitle -eq 'CloudGaming WGC test pattern' }
    if (-not $approved -or
            $window.SessionId -eq 0 -or $window.SessionId -ne (Get-Process -Id $PID).SessionId -or
            $window.MainWindowHandle -eq [IntPtr]::Zero) {
        throw 'The interactive QA pattern window is not available.'
    }
    $handle = $window.MainWindowHandle
    $probeLog = Join-Path $env:TEMP 'cloudgaming-wgc-probe.stderr'
    $source = @('d3d11screencapturesrc','capture-api=wgc',"adapter=$AdapterIndex","window-handle=$($handle.ToInt64())",
        '!','d3d11convert','!','video/x-raw(memory:D3D11Memory),format=NV12,width=1920,height=1080,framerate=60/1')
}
$audio = if ($GtaEnhanced) {
    @('wasapi2src','loopback=true','loopback-mode=include-process-tree',"loopback-target-pid=$PatternWindowPid",'low-latency=true')
} else { @('audiotestsrc','is-live=true','volume=0.02') }
$pipeline = @('-v','whipclientsink','name=sender',"signaller::whip-endpoint=$Endpoint",'video-caps=video/x-h264','audio-caps=audio/x-opus')
if ($PilotStun) { $pipeline += 'stun-server=stun://31.97.46.227:27049' }
$rawQueue = @('queue')
$encodedQueue = @('queue')
$rate = @('bitrate=15000')
if ($PilotLowDelay) {
    $rawQueue += @('max-size-buffers=2','max-size-bytes=0','max-size-time=0','leaky=downstream')
    $encodedQueue += @('max-size-buffers=4','max-size-bytes=0','max-size-time=0')
    $rate = @('bitrate=10000','rc-mode=cbr','vbv-buffer-size=350')
}
$pipeline += $source + @(
    '!','tee','name=captured',
    'captured.','!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream','!',
    'fpsdisplaysink','name=capture_rate','video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000',
    'captured.','!') + $rawQueue + @('!','nvd3d11h264enc','preset=p3','bframes=0','gop-size=60','zerolatency=true') + $rate + @('!',
    'h264parse','config-interval=-1','!','video/x-h264,stream-format=byte-stream,alignment=au','!','tee','name=encoded',
    'encoded.','!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream','!',
    'fpsdisplaysink','name=encode_rate','video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000',
    'encoded.','!') + $encodedQueue + @('!','sender.video_0') + $audio + @(
    '!','audioconvert','!','audioresample','!','opusenc','!','sender.audio_0')
$env:GST_DEBUG = '3'
$stdout = "$probeLog.stdout"
$proc = Start-Process -FilePath $launch -ArgumentList $pipeline -NoNewWindow -PassThru -RedirectStandardError $probeLog -RedirectStandardOutput $stdout
$null = $proc.Handle
try {
    $until = [Diagnostics.Stopwatch]::StartNew()
    while ($until.Elapsed.TotalSeconds -lt $DurationSeconds -and -not $proc.WaitForExit(500)) {
        if ($PatternWindowPid) {
            $window.Refresh()
            if ($window.HasExited -or $window.MainWindowHandle -ne $handle) {
                throw 'The QA pattern window closed.'
            }
            if ($GtaEnhanced -and (-not [QAGtaWindow]::BelongsTo($handle, $PatternWindowPid) -or
                [QAGtaWindow]::IsIconic($handle) -or -not [QAGtaWindow]::IsWindowVisible($handle))) {
                throw 'The GTA Enhanced window is no longer visible.'
            }
        }
    }
    if ($proc.HasExited -and $proc.ExitCode -ne 0) {
        $errorMessage = (Get-Content -LiteralPath $probeLog -Tail 12) + (Get-Content -LiteralPath $stdout -Tail 8)
        $errorMessage = $errorMessage -replace $Endpoint,'[probe]'
        throw "Windows WebRTC pipeline exited early ($($proc.ExitCode)). $errorMessage"
    }
} finally {
    if (-not $proc.HasExited) { Stop-Process -InputObject $proc -Force }
}
