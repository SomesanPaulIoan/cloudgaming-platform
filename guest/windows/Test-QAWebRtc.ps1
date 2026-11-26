# Streams a generated diagnostic pattern and test tone from the Windows GPU, with no desktop capture.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[a-zA-Z0-9_-]{32}/whip$')]
    [string]$Endpoint,
    [ValidateRange(0,2147483647)][int]$PatternWindowPid = 0,
    [switch]$Direct3DPattern,
    [ValidateRange(-1,15)][int]$AdapterIndex = -1
)
$ErrorActionPreference = 'Stop'
$root = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64','Machine')
if (-not $root) { $root = 'C:\gstreamer\1.0\msvc_x86_64' }
$launch = Join-Path $root 'bin\gst-launch-1.0.exe'
$probeLog = Join-Path $env:ProgramData 'CloudGamingV2\webrtc-probe.stderr'
$source = @('videotestsrc','is-live=true','pattern=ball','!','video/x-raw,format=NV12,width=1920,height=1080,framerate=60/1','!','d3d11upload')
if ($PatternWindowPid) {
    $window = Get-Process -Id $PatternWindowPid
    $approved = if ($Direct3DPattern) {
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
$pipeline = @('-v','whipclientsink','name=sender',"signaller::whip-endpoint=$Endpoint",'video-caps=video/x-h264','audio-caps=audio/x-opus'
) + $source + @(
    '!','tee','name=captured',
    'captured.','!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream','!',
    'fpsdisplaysink','name=capture_rate','video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000',
    'captured.','!','queue','!','nvd3d11h264enc','preset=p3','bitrate=15000','bframes=0','gop-size=60','zerolatency=true','!',
    'h264parse','config-interval=-1','!','video/x-h264,stream-format=byte-stream,alignment=au','!','tee','name=encoded',
    'encoded.','!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream','!',
    'fpsdisplaysink','name=encode_rate','video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000',
    'encoded.','!','queue','!','sender.video_0',
    'audiotestsrc','is-live=true','volume=0.02','!','audioconvert','!','audioresample','!','opusenc','!','sender.audio_0')
$env:GST_DEBUG = '3'
$stdout = "$probeLog.stdout"
$proc = Start-Process -FilePath $launch -ArgumentList $pipeline -NoNewWindow -PassThru -RedirectStandardError $probeLog -RedirectStandardOutput $stdout
$null = $proc.Handle
try {
    $until = [Diagnostics.Stopwatch]::StartNew()
    while ($until.Elapsed.TotalSeconds -lt 90 -and -not $proc.WaitForExit(500)) {
        if ($PatternWindowPid) {
            $window.Refresh()
            if ($window.HasExited -or $window.MainWindowHandle -ne $handle) {
                throw 'The QA pattern window closed.'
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
