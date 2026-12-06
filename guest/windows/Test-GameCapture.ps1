# Local QA capture or private WebRTC transmitter in the interactive game session.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateRange(1,2147483647)][int]$GamePid,
    [Parameter(Mandatory)][string]$GStreamerBin,
    [ValidateSet('Cyberpunk2077','RDR2','HogwartsLegacy','GTA5','GTA5_Enhanced',
                 'cs2','dota2','Overwatch','TslGame','aces','Warframe.x64')]
    [string]$ProcessName = 'GTA5_Enhanced',
    [switch]$PrivateWebRTC
)
$ErrorActionPreference = 'Stop'
$process = Get-Process -Id $GamePid
if ($process.ProcessName -ne $ProcessName -or $process.SessionId -ne (Get-Process -Id $PID).SessionId -or
        $process.SessionId -eq 0 -or $process.MainWindowHandle -eq [IntPtr]::Zero) {
    throw 'Approved game window was not found in this session.'
}
$bin = (Resolve-Path -LiteralPath $GStreamerBin).Path
$inspect = Join-Path $bin 'gst-inspect-1.0.exe'
$launch = Join-Path $bin 'gst-launch-1.0.exe'
$plugins = @('d3d11screencapturesrc','d3d11convert','nvd3d11h264enc','h264parse')
$plugins += if ($PrivateWebRTC) { @('webrtcsink','wasapi2src','audioconvert','audioresample','opusenc','queue') } else { 'fakesink' }
foreach ($name in $plugins) {
    & $inspect $name | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Missing GStreamer element: $name." }
}
$handle = $process.MainWindowHandle.ToInt64()
$source = @('-e', 'd3d11screencapturesrc', 'capture-api=wgc', "window-handle=$handle")
if (-not $PrivateWebRTC) { $source += 'num-buffers=600' }
$arguments = $source + @(
    '!', 'd3d11convert', '!', 'video/x-raw(memory:D3D11Memory),format=NV12,width=1920,height=1080,framerate=60/1',
    '!', 'nvd3d11h264enc', 'preset=p3', 'bitrate=15000', 'gop-size=60', 'bframes=0', 'zerolatency=true',
    '!', 'h264parse'
)
if ($PrivateWebRTC) {
    # The server is reachable only within the guest. No Windows desktop is a source.
    $arguments += @(
        '!', 'video/x-h264,stream-format=byte-stream,alignment=au', '!', 'sender.video_0',
        'webrtcsink', 'name=sender', 'run-signalling-server=true', 'signalling-server-host=127.0.0.1',
        'signalling-server-port=8443', 'run-web-server=false', 'signaller::uri=ws://127.0.0.1:8443',
        'video-caps=video/x-h264', 'audio-caps=audio/x-opus',
        'wasapi2src', 'loopback=true', 'loopback-mode=include-process-tree',
        "loopback-target-pid=$GamePid", 'low-latency=true', '!', 'audioconvert', '!', 'audioresample',
        '!', 'audio/x-raw,rate=48000,channels=2', '!', 'opusenc',
        '!', 'queue', 'max-size-buffers=4', 'max-size-time=0', 'max-size-bytes=0', '!', 'sender.audio_0'
    )
} else {
    $arguments += @('!', 'fakesink', 'sync=false')
}
# Arguments are locally constructed; no paths or commands are accepted from a web client.
$pipe = Start-Process -FilePath $launch -ArgumentList $arguments -NoNewWindow -PassThru
if ($PrivateWebRTC) {
    try {
        while (-not $pipe.WaitForExit(1000)) {
            $process.Refresh()
            if ($process.HasExited -or $process.MainWindowHandle.ToInt64() -ne $handle) { break }
        }
        if ($pipe.HasExited -and $pipe.ExitCode -ne 0) { throw 'Private WebRTC sender failed.' }
    } finally {
        if (-not $pipe.HasExited) { Stop-Process -Id $pipe.Id }
    }
    exit 0
}
if (-not $pipe.WaitForExit(30000)) {
    Stop-Process -Id $pipe.Id
    throw 'The bounded capture probe timed out.'
}
if ($pipe.ExitCode -ne 0) { throw 'The WGC/NVENC probe exited with an error.' }
