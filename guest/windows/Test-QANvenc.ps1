# Run a bounded hardware encode in the Windows guest. No user content is captured.
[CmdletBinding()]
param([Parameter(Mandatory)][ValidatePattern('^GPU-[0-9a-fA-F-]{36}$')][string]$GpuUuid)
$ErrorActionPreference = 'Stop'
$tool = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
$adapter = @(& $tool '--query-gpu=uuid,name,driver_version' '--format=csv,noheader')
if ($LASTEXITCODE -ne 0 -or $adapter.Count -ne 1 -or ($adapter[0] -split ',')[0] -ne $GpuUuid) {
    throw 'Expected the dedicated RTX adapter in Windows.'
}
$paths = @($env:GSTREAMER_1_0_ROOT_MSVC_X86_64,
    [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64','Machine'),
    'C:\gstreamer\1.0\msvc_x86_64',
    'C:\Program Files\gstreamer\1.0\msvc_x86_64') | Where-Object { $_ }
$bin = $paths | ForEach-Object { Join-Path $_ 'bin' } |
    Where-Object { Test-Path (Join-Path $_ 'gst-launch-1.0.exe') } | Select-Object -First 1
if (-not $bin) { throw 'GStreamer binary was not found.' }
$inspect = Join-Path $bin 'gst-inspect-1.0.exe'
& $inspect 'nvd3d11h264enc' 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'D3D11 NVENC is unavailable.' }
& $inspect 'webrtcsink' 2>$null | Out-Null
$webRtcPlugin = $LASTEXITCODE -eq 0
$out = Join-Path $env:ProgramData ('CloudGamingV2\nvenc-' + [Guid]::NewGuid().ToString('N') + '.h264')
$timer = [Diagnostics.Stopwatch]::StartNew()
$pipeline = @('-q','videotestsrc','num-buffers=120','pattern=ball','!',
    'video/x-raw,format=NV12,width=1920,height=1080,framerate=60/1','!','d3d11upload','!',
    'nvd3d11h264enc','preset=p3','bitrate=15000','bframes=0','zerolatency=true','!',
    'h264parse','!','video/x-h264,stream-format=byte-stream,alignment=au','!','filesink',"location=$($out.Replace('\','/'))")
$errorPath = "$out.stderr"
$proc = Start-Process -FilePath (Join-Path $bin 'gst-launch-1.0.exe') -ArgumentList $pipeline -NoNewWindow -PassThru -RedirectStandardError $errorPath
$null = $proc.Handle
if (-not $proc.WaitForExit(30000)) {
    Stop-Process -InputObject $proc
    throw 'GStreamer pipeline timed out.'
}
if ($proc.ExitCode -ne 0 -or -not (Test-Path $out) -or (Get-Item -LiteralPath $out).Length -lt 4096) {
    $diagnostic = Get-Content -LiteralPath $errorPath -TotalCount 10
    throw "NVENC pipeline exit $($proc.ExitCode). $diagnostic"
}
@{ adapter = $adapter[0]; encoded_bytes = (Get-Item -LiteralPath $out).Length;
   elapsed_ms = $timer.ElapsedMilliseconds; requested_frames = 120; webrtcsink = $webRtcPlugin } |
    ConvertTo-Json -Compress
