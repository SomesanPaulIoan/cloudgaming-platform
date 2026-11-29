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
    [switch]$PilotLan,
    [switch]$PilotDirectSender,
    [switch]$PilotDirectAudio,
    [switch]$PilotGcc1ms,
    [switch]$PilotLowDelay,
    [switch]$PilotDxgi,
    [switch]$PilotGameOnly,
    [switch]$PilotTrace,
    [switch]$PilotVideoOnly,
    [ValidateSet(0,5000,8000,12000,15000)][int]$PilotVideoKbps = 0,
    [switch]$PilotGccFollow,
    [ValidateSet(-1,0,10,20)][int]$PilotFecPercent = -1,
    [switch]$PilotOpus10ms,
    [switch]$PilotWhipVideoUnsynced,
    [switch]$PilotDataChannel,
    [ValidateRange(-1,15)][int]$AdapterIndex = -1,
    [ValidateRange(90,750)][int]$DurationSeconds = 90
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
if ($PilotDxgi -and (!$GtaEnhanced -or !$PilotLowDelay -or $UseWindowAdapter)) { throw 'DXGI requires the private GTA pilot.' }
if ($PilotGameOnly -and (!$GtaEnhanced -or !$PilotDataChannel -or $PilotDxgi -or $PilotGcc1ms)) {
    throw 'Game-only requires GTA window capture and DataChannel input.'
}
$source = @('videotestsrc','is-live=true','pattern=ball','!','video/x-raw,format=NV12,width=1920,height=1080,framerate=60/1','!','d3d11upload')
$conversion = @()
if ($PilotDirectAudio -and (!$PilotDirectSender -or !$PilotGameOnly -or $PilotVideoOnly)) {
    throw 'Direct audio requires the private Game-Only sender.'
}
if (($PilotVideoKbps -or $PilotGccFollow) -and !$PilotVideoOnly -and !$PilotDirectAudio) { throw 'Rate trials require a fixed pilot profile.' }
if ($PilotFecPercent -ge 0 -and ((!$PilotVideoOnly -and !$PilotDirectAudio) -or $PilotVideoKbps -ne 5000 -or $PilotGccFollow)) {
    throw 'FEC trials require the fixed 5 Mbps video-only profile.'
}
if ($PilotVideoOnly -and !$PilotTrace) { throw 'Video-only requires the private diagnostic profile.' }
if ($PilotOpus10ms -and (!$PilotTrace -or $PilotVideoOnly)) { throw 'Opus trial requires private audio tracing.' }
if ($PilotTrace -and ((!$PilotDxgi -and !$PilotGameOnly) -or !$PilotDataChannel)) { throw 'Tracing requires the GTA DataChannel pilot.' }
if ($DurationSeconds -gt 600 -and !$PilotTrace) { throw 'Extended duration requires private pipeline tracing.' }
if ($PilotWhipVideoUnsynced -and !$PilotTrace) { throw 'The WHIP experiment requires private pipeline tracing.' }
if ($PilotGcc1ms -and (!$PilotDirectSender -or !$PilotTrace -or !$PilotVideoOnly -or !$PilotDataChannel)) {
    throw 'GCC pacing QA requires the traced direct video-only sender.'
}
$startup = [Diagnostics.Stopwatch]::StartNew()
$startupReceipt = Join-Path $env:TEMP 'cloudgaming-gta-startup-timing.log'
if ($PilotTrace) { Set-Content -LiteralPath $startupReceipt -Value 'entry 0' }
function Trace-Startup([string]$Phase) {
    if ($PilotTrace) {
        Add-Content -LiteralPath $startupReceipt -Value "$Phase $($startup.ElapsedMilliseconds)"
    }
}
function Trace-Stage([string]$Name) {
    if ($PilotTrace) { @('!', 'identity', "name=$Name", 'silent=false') }
}
$traceDxgi = @(Trace-Stage 'trace_dxgi')
$traceSelected = @(Trace-Stage 'trace_selected')
$traceEncodeIn = @(Trace-Stage 'trace_encode_in')
$traceEncodeOut = @(Trace-Stage 'trace_encode_out')
$traceParseOut = @(Trace-Stage 'trace_parse_out')
$traceWhip = @(Trace-Stage 'trace_whip')
$traceAudio = @(Trace-Stage 'trace_audio_encode_out')
$traceAudioSource = @(Trace-Stage 'trace_wasapi_out')
if ($GtaEnhanced) {
    . (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
    & (Join-Path $PSScriptRoot 'Test-QAGraphics.ps1') -TopologyOnly
    Trace-Startup 'graphics-ready'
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
    Trace-Startup 'signature-valid'
    $hardwareLuids = @($adapterInventory | Where-Object {
        $_.Vendor -eq 4318 -and -not $_.Software
    } | ForEach-Object Luid)
    $hardwareSamples = 0
    # Filter in the provider so unrelated GPU engines are not marshalled to PowerShell.
    $engineFilter = "Name LIKE 'pid_${PatternWindowPid}_%' AND Name LIKE '%engtype_3D' AND UtilizationPercentage > 0"
    for ($sample = 0; $sample -lt 5; $sample++) {
        $engines = @(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -Filter $engineFilter |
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
        if ($sample -lt 4) { Start-Sleep -Milliseconds 600 }
    }
    if ($hardwareSamples -lt 3) { throw 'GTA hardware rendering is not yet confirmed.' }
    Trace-Startup 'hardware-verified'
    Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QAGtaWindow {
    [DllImport("user32.dll")] public static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);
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
    $capture = @('capture-api=wgc',"adapter=$AdapterIndex","window-handle=$($handle.ToInt64())")
    if ($PilotGameOnly) { $capture += @('window-capture-mode=client','show-cursor=false') }
    $capturePacing = @()
    if ($PilotDxgi) {
        Add-Type -AssemblyName System.Windows.Forms
        $screen = [Windows.Forms.Screen]::FromHandle($handle)
        $outputs = @($adapterInventory.Outputs | Where-Object Attached)
        $monitor = [QAGtaWindow]::MonitorFromWindow($handle, 0)
        if ($outputs.Count -ne 1 -or $monitor -eq [IntPtr]::Zero -or
            $outputs[0].Name -ne $screen.DeviceName -or $outputs[0].Name -notin $nvidia[0].Outputs.Name) {
            throw 'DXGI requires the single dedicated NVIDIA monitor containing GTA.'
        }
        $capture = @('capture-api=dxgi',"monitor-handle=$($monitor.ToInt64())")
        $capturePacing = @('!', 'video/x-raw(memory:D3D11Memory),framerate=120/1') +
            $traceDxgi + @('!', 'videorate', 'drop-only=true')
    }
    $source = @('d3d11screencapturesrc') + $capture + $capturePacing + @(
        '!', 'video/x-raw(memory:D3D11Memory),framerate=60/1')
    $conversion = @('!', 'd3d11convert', '!',
        'video/x-raw(memory:D3D11Memory),format=NV12,width=1920,height=1080')
}
$audio = if ($GtaEnhanced) {
    @('wasapi2src','name=pilot_wasapi','loopback=true','loopback-mode=include-process-tree',"loopback-target-pid=$PatternWindowPid",'low-latency=true')
} else { @('audiotestsrc','is-live=true','volume=0.02') }
$pipeline = @('-v','whipclientsink','name=sender',"signaller::whip-endpoint=$Endpoint",'video-caps=video/x-h264')
if (!$PilotVideoOnly) { $pipeline += 'audio-caps=audio/x-opus' }
if ($PilotVideoKbps -or $PilotGccFollow) {
    $videoTargetKbps = if ($PilotVideoKbps) { $PilotVideoKbps } else { 10000 }
    # Keep one fifth of the GCC ceiling available to RTP overhead and recovery.
    $gccMaxBps = $videoTargetKbps * 1250
    $pipeline += "max-bitrate=$gccMaxBps"
    if ($PilotGccFollow) { $pipeline += 'start-bitrate=6250000' }
}
if ($PilotLan -and (!$PilotTrace -or !$PilotDataChannel -or $PilotStun)) { throw 'LAN requires traced DataChannel input and local ICE.' }
if ($PilotStun) { $pipeline += 'stun-server=stun://31.97.46.227:27049' }
$transport = @('!','sender.video_0')
if ($PilotDirectSender) {
    if ((!$PilotLan -and !$PilotStun) -or !$PilotTrace -or (!$PilotDxgi -and !$PilotGameOnly) -or (!$PilotVideoOnly -and !$PilotDirectAudio) -or $PilotGccFollow -or $PilotVideoKbps -ne 5000 -or $PilotFecPercent -ne 10) {
        throw 'Direct sender requires fixed 5 Mbps traced GTA and an explicit ICE route.'
    }
    $pipeline = @('-v','webrtcbin','name=direct_sender','bundle-policy=max-bundle')
    if ($PilotStun) { $pipeline += 'stun-server=stun://31.97.46.227:27049' }
    $transport = @('!','rtph264pay','name=direct_pay','mtu=1200','pt=96','config-interval=-1','aggregate-mode=zero-latency',
        '!','application/x-rtp,media=video,encoding-name=H264,clock-rate=90000,payload=96,rtcp-fb-transport-cc=(boolean)true',
        '!','direct_sender.sink_0')
}
$rawQueue = @('queue')
$encodedQueue = @('queue')
if ($PilotTrace) { $encodedQueue += 'name=pilot_encoded_queue' }
$rate = @('bitrate=15000')
if ($PilotLowDelay) {
    $rawQueue += @('max-size-buffers=2','max-size-bytes=0','max-size-time=0','leaky=downstream')
    $encodedQueue += @('max-size-buffers=4','max-size-bytes=0','max-size-time=0')
    $targetKbps = if ($PilotVideoKbps) { $PilotVideoKbps } else { 10000 }
    if ($PilotGccFollow) { $targetKbps = [Math]::Min($targetKbps, 5000) }
    $rate = @("bitrate=$targetKbps",'rc-mode=cbr','vbv-buffer-size=350')
}
$handoff = if ($PilotDirectSender) {
    $traceWhip + $transport
} else {
    @('!') + $encodedQueue + $traceWhip + $transport
}
$encoderName = if ($PilotGccFollow) { 'pilot_adaptive_nvenc' } else { 'pilot_nvenc' }
$pipeline += $source + $traceSelected + @(
    '!','tee','name=captured',
    'captured.','!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream','!',
    'fpsdisplaysink','name=capture_rate','video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000',
    'captured.','!') + $rawQueue + $conversion + $traceEncodeIn + @('!','nvd3d11h264enc',"name=$encoderName",'preset=p3','bframes=0','rc-lookahead=0','gop-size=60','zerolatency=true') + $rate + $traceEncodeOut + @('!', 'h264parse', 'config-interval=-1',
    '!','video/x-h264,stream-format=byte-stream,alignment=au') + $traceParseOut + @('!','tee','name=encoded',
    'encoded.','!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream','!',
    'fpsdisplaysink','name=encode_rate','video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000',
    'encoded.') + $handoff
if (!$PilotVideoOnly) {
    $opus = @('opusenc')
    if ($PilotOpus10ms) { $opus += 'frame-size=10' }
    $audioTransport = if ($PilotDirectAudio) {
        @('!', 'rtpopuspay', 'name=direct_audio_pay', 'pt=111', '!',
          'application/x-rtp,media=audio,encoding-name=OPUS,clock-rate=48000,payload=111', '!', 'direct_sender.sink_1')
    } else { @('!','sender.audio_0') }
    $pipeline += $audio + $traceAudioSource + @('!','audioconvert','!','audioresample','!') + $opus + $traceAudio + $audioTransport
}
if ($PilotTrace) {
    $pipeline += @('captured.','!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream',
        '!','d3d11convert','!','video/x-raw(memory:D3D11Memory),format=BGRA,width=64,height=36',
        '!','d3d11download','!','appsink','name=pilot_pixels','emit-signals=true','sync=false','max-buffers=2','drop=true')
}
$env:GST_DEBUG = '3'
$stdout = "$probeLog.stdout"
$program = $launch
if ($PilotDataChannel) {
    if (!$GtaEnhanced) { throw 'The DataChannel requires the verified pilot game.' }
    $program = "$PSHOME\powershell.exe"
    $description = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($pipeline | Select-Object -Skip 1) -join ' '))
    $receiver = Join-Path $PSScriptRoot 'Run-QAPilotInput.ps1'
    $pipeline = @('-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned','-File',('"' + $receiver + '"'),
        '-Pipeline',$description,'-WhipEndpoint',$Endpoint)
    if ($PilotGameOnly) { $pipeline += @('-GameOnlyWindow', [string]$handle.ToInt64()) }
    if ($PilotFecPercent -ge 0) { $pipeline += @('-PilotFecPercent', [string]$PilotFecPercent) }
    if ($PilotLan) { $pipeline += '-PilotLan' }
    if ($PilotWhipVideoUnsynced) { $pipeline += '-PilotWhipVideoUnsynced' }
    if ($PilotTrace) { $pipeline += '-PilotStartupTrace' }
}
$registry = $null
if ($PilotGcc1ms) {
    $pluginDir = Join-Path $env:ProgramData 'CloudGamingV2\GccPacerQA'
    $plugin = Join-Path $pluginDir 'gstrsrtp.dll'
    if (!(Test-Path -LiteralPath $plugin -PathType Leaf)) { throw 'QA GCC plugin is missing.' }
    $registry = Join-Path $env:TEMP ('cloudgaming-gcc-qa-' + [Guid]::NewGuid().ToString('N') + '.bin')
    $env:GST_REGISTRY_1_0 = $registry
    $env:GST_PLUGIN_PATH_1_0 = $pluginDir
    $env:PCG_QA_GCC_PACING_1MS = '1'
}
$stopRequested = $null
try {
    if ($PilotGcc1ms) {
        $inspect = & (Join-Path $root 'bin\gst-inspect-1.0.exe') rtpgccbwe
        if ($LASTEXITCODE -ne 0 -or !($inspect -match ('^\s*Filename\s+' + [regex]::Escape($plugin) + '\s*$'))) {
            throw 'GStreamer did not select the QA GCC plugin.'
        }
    }
    if ($PilotDataChannel) {
        $stopEventName = 'Local\CloudGamingPilot-' + [Guid]::NewGuid().ToString('N')
        $stopRequested = [Threading.EventWaitHandle]::new($false, [Threading.EventResetMode]::ManualReset, $stopEventName)
        $pipeline += @('-PilotStopEvent', $stopEventName)
    }
    Trace-Startup 'sender-starting'
    $proc = Start-Process -FilePath $program -ArgumentList $pipeline -NoNewWindow -PassThru -RedirectStandardError $probeLog -RedirectStandardOutput $stdout
    Trace-Startup 'sender-started'
} finally {
    if (!$proc -and $stopRequested) { $stopRequested.Dispose() }
    if (!$proc -and $registry) { Remove-Item -LiteralPath $registry -ErrorAction SilentlyContinue }
}
$null = $proc.Handle
try {
    $until = [Diagnostics.Stopwatch]::StartNew()
    while ($until.Elapsed.TotalSeconds -lt $DurationSeconds -and -not $proc.WaitForExit(500)) {
        if ($PatternWindowPid) {
            $window.Refresh()
            if ($window.HasExited -or $window.MainWindowHandle -ne $handle) {
                throw 'The QA pattern window closed.'
            }
            if ($PilotDxgi -and [QAGtaWindow]::MonitorFromWindow($handle, 0) -ne $monitor) {
                throw 'GTA left the dedicated DXGI monitor.'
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
    if ($stopRequested) {
        if (!$proc.HasExited) {
            $null = $stopRequested.Set()
            $null = $proc.WaitForExit(2500)
        }
        $stopRequested.Dispose()
    }
    if (-not $proc.HasExited) {
        Stop-Process -InputObject $proc -Force
        $proc.WaitForExit()
    }
    if ($PilotDataChannel -and $proc.ExitCode -ne 0) {
        Add-Type -Path (Join-Path $PSScriptRoot 'QAPilotSendInput.cs')
        foreach ($key in (48..57 + 65..90 + @(13,16,27,32,37,38,39,40))) {
            $null = [QAPilotInput]::Keyboard($key,$false)
        }
        $null = [QAPilotInput]::Pointer(0,0,4)
        $null = [QAPilotInput]::Pointer(0,0,16)
    }
    if ($registry) { Remove-Item -LiteralPath $registry -ErrorAction SilentlyContinue }
}
