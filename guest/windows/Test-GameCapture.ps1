# Local QA probe. Runs in the same unprivileged interactive session as the game.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateRange(1,2147483647)][int]$GamePid,
    [Parameter(Mandatory)][string]$GStreamerBin,
    [ValidateSet('GTA5','GTA5_Enhanced')][string]$ProcessName = 'GTA5_Enhanced'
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
foreach ($name in @('d3d11screencapturesrc','d3d11convert','nvd3d11h264enc','h264parse','fakesink')) {
    & $inspect $name | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Missing GStreamer element: $name." }
}
$handle = $process.MainWindowHandle.ToInt64()
$arguments = @(
    '-e', 'd3d11screencapturesrc', 'capture-api=wgc', "window-handle=$handle", 'num-buffers=600',
    '!', 'd3d11convert', '!', 'video/x-raw(memory:D3D11Memory),format=NV12,width=1920,height=1080,framerate=60/1',
    '!', 'nvd3d11h264enc', 'preset=p3', 'bitrate=15000', 'gop-size=60', 'bframes=0', 'zerolatency=true',
    '!', 'h264parse', '!', 'fakesink', 'sync=false'
)
# Arguments are locally constructed; no paths or commands are accepted from a web client.
$pipe = Start-Process -FilePath $launch -ArgumentList $arguments -NoNewWindow -PassThru
if (-not $pipe.WaitForExit(30000)) {
    Stop-Process -Id $pipe.Id
    throw 'The bounded capture probe timed out.'
}
if ($pipe.ExitCode -ne 0) { throw 'The WGC/NVENC probe exited with an error.' }
