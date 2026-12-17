# Streams a generated diagnostic pattern and test tone from the Windows GPU, with no desktop capture.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[a-zA-Z0-9_-]{32}/whip$')]
    [string]$Endpoint,
    [ValidateRange(0,2147483647)][int]$PatternWindowPid = 0,
    [switch]$Direct3DPattern,
    [switch]$SyntheticPattern,
    [switch]$SyntheticDxgi,
    [switch]$SyntheticDirectSource,
    [switch]$DeveloperDesktop,
    [ValidateSet('wgc','dxgi')][string]$DeveloperCapture = 'wgc',
    [switch]$GtaEnhanced,
    [ValidateSet('auth','game')][string]$CustomerPhase,
    [ValidateSet(1091500,1174180,990080,271590,3240220,730,570,2357570,578080,236390,230410)][int]$CustomerAppId = 3240220,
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
    [ValidateSet(0,5000,8000,12000,15000,20000,25000)][int]$PilotVideoKbps = 0,
    [switch]$PilotGccFollow,
    [ValidateSet(-1,0,10,20)][int]$PilotFecPercent = -1,
    [ValidateSet(64,96,128,160,192)][int]$PilotAudioKbps = 64,
    [ValidateSet(10,20)][int]$PilotAudioFrameMs = 20,
    [ValidateSet(0,10,20,30)][int]$PilotPlayoutMaxMs = 0,
    [switch]$PilotSeparateAudioSync,
    [ValidateSet(1920,2560)][int]$PilotWidth = 1920,
    [ValidateSet(1080,1440)][int]$PilotHeight = 1080,
    [switch]$PilotOpus10ms,
    [switch]$PilotWhipVideoUnsynced,
    [switch]$PilotDataChannel,
    [ValidateRange(0,65535)][int]$IceMinPort = 0,
    [ValidateRange(0,65535)][int]$IceMaxPort = 0,
    [ValidatePattern('^turn://[^''"\s]+@[0-9a-fA-F.:\[\]]+:[0-9]{1,5}$')][string]$PilotTurnUrl,
    [ValidateRange(-1,15)][int]$AdapterIndex = -1,
    [ValidateRange(90,14700)][int]$DurationSeconds = 90
)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class CloudGamingDpi {
    [DllImport("user32.dll", SetLastError=true)]
    static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    public static bool EnablePerMonitorV2() {
        return SetProcessDpiAwarenessContext(new IntPtr(-4)) ||
            Marshal.GetLastWin32Error() == 5;
    }
}
'@
if (![CloudGamingDpi]::EnablePerMonitorV2()) {
    throw 'The streaming process could not enable per-monitor DPI awareness.'
}
$diagnosticDirectory = Join-Path $env:SystemRoot 'Temp\CloudGaming'
$null = [IO.Directory]::CreateDirectory($diagnosticDirectory)
$diagnosticPath = Join-Path $diagnosticDirectory 'catalog-sender.log'
function Write-CatalogSenderLog([string]$Message) {
    $safe = $Message -replace '/[a-zA-Z0-9_-]{32}/','/[probe]/'
    Add-Content -LiteralPath $diagnosticPath -Value (
        (Get-Date).ToUniversalTime().ToString('o') + ' ' + $safe)
}
Write-CatalogSenderLog "START phase=$CustomerPhase app=$CustomerAppId pid=$PID"
trap {
    Write-CatalogSenderLog ('ERROR ' + $_.Exception.ToString())
    if ($GtaEnhanced) {
        [IO.File]::WriteAllText(
            (Join-Path $diagnosticDirectory 'cloudgaming-gta-probe.failure'),
            ($_.Exception.Message -replace '/[a-zA-Z0-9_-]{32}/','/[probe]/'))
    }
    exit 1
}
if (($IceMinPort -eq 0) -ne ($IceMaxPort -eq 0) -or
    ($IceMinPort -ne 0 -and ($IceMinPort -lt 1024 -or $IceMinPort -gt $IceMaxPort))) {
    throw 'Invalid WebRTC UDP port range.'
}
if (($PilotWidth -eq 1920 -and $PilotHeight -ne 1080) -or
    ($PilotWidth -eq 2560 -and $PilotHeight -ne 1440)) {
    throw 'Unsupported customer display resolution.'
}
if ($CustomerAppId -ne 3240220 -and (!$CustomerPhase -or !$PilotGameOnly -or !$PilotDirectSender)) {
    throw 'Catalog games require an isolated customer window and the direct sender.'
}
$root = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64','Machine')
if (-not $root) { $root = 'C:\gstreamer\1.0\msvc_x86_64' }
$launch = Join-Path $root 'bin\gst-launch-1.0.exe'
$patternExe = Join-Path $PSScriptRoot 'QAPatternSwapchain.exe'
$probeLog = Join-Path $env:SystemRoot 'Temp\cloudgaming-webrtc-probe.stderr'
Write-CatalogSenderLog 'VALIDATED'
if ($PilotDxgi -and (!$GtaEnhanced -or !$PilotLowDelay -or $UseWindowAdapter)) { throw 'DXGI requires the private GTA pilot.' }
if ($PilotGameOnly -and (!$GtaEnhanced -or !$PilotDataChannel -or $PilotDxgi -or $PilotGcc1ms)) {
    throw 'Game-only requires GTA window capture and DataChannel input.'
}
if ($CustomerPhase -and (!$GtaEnhanced -or !$PilotGameOnly -or !$PilotDirectSender -or
    ($CustomerPhase -eq 'auth' -and (!$PilotVideoOnly -or $PilotDirectAudio)))) {
    throw 'Customer capture requires the isolated direct window sender.'
}
$source = @('videotestsrc','is-live=true','pattern=ball','!',"video/x-raw,format=NV12,width=$PilotWidth,height=$PilotHeight,framerate=60/1",'!','d3d11upload')
$conversion = @()
if ($PilotDirectAudio -and (!$PilotDirectSender -or
        (!$PilotGameOnly -and !$DeveloperDesktop) -or $PilotVideoOnly)) {
    throw 'Direct audio requires the private Game-Only or Developer sender.'
}
if (($PilotVideoKbps -or $PilotGccFollow) -and !$PilotVideoOnly -and !$PilotDirectAudio) { throw 'Rate trials require a fixed pilot profile.' }
if ($PilotFecPercent -ge 0 -and ((!$PilotVideoOnly -and !$PilotDirectAudio) -or
        ($PilotGccFollow -and !$DeveloperDesktop))) {
    throw 'FEC trials require a fixed direct video profile.'
}
if ($PilotVideoOnly -and !$PilotTrace) { throw 'Video-only requires the private diagnostic profile.' }
if ($PilotOpus10ms -and (!$PilotTrace -or $PilotVideoOnly)) { throw 'Opus trial requires private audio tracing.' }
if ($PilotSeparateAudioSync -and
    (!$PilotDirectAudio -or !$PilotTrace -or !$PilotGameOnly)) {
    throw 'Separate audio sync requires the private direct-audio sender.'
}
if ($PilotTrace -and ((!$PilotDxgi -and !$PilotGameOnly -and !$SyntheticPattern -and !$DeveloperDesktop) -or
        (!$PilotDataChannel -and !$SyntheticPattern))) {
    throw 'Tracing requires the GTA DataChannel pilot.'
}
if ($DurationSeconds -gt 600 -and !$PilotTrace) { throw 'Extended duration requires private pipeline tracing.' }
if ($DurationSeconds -gt 750 -and $CustomerPhase -ne 'game' -and !$DeveloperDesktop) {
    throw 'Extended runtime requires a catalog game or developer desktop stream.'
}
if ($PilotWhipVideoUnsynced -and !$PilotTrace) { throw 'The WHIP experiment requires private pipeline tracing.' }
if ($PilotGcc1ms -and (!$PilotDirectSender -or !$PilotTrace -or !$PilotVideoOnly -or !$PilotDataChannel)) {
    throw 'GCC pacing QA requires the traced direct video-only sender.'
}
if ($DeveloperDesktop -and $PilotVideoKbps -gt 12000) {
    # The latency profile encodes 1080p at a 12 Mbps CBR ceiling.
    $PilotVideoKbps = 12000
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
if ($DeveloperDesktop) {
    if ($CustomerPhase -or $PilotGameOnly -or $PilotDxgi -or $PilotGcc1ms -or
            !$PilotDirectSender -or !$PilotDataChannel) {
        throw 'Developer desktop requires the isolated direct sender.'
    }
    & (Join-Path $PSScriptRoot 'Test-QAGraphics.ps1') -TopologyOnly
    $inventory = Join-Path $env:TEMP 'cloudgaming-qa-graphics.json'
    $adapterInventory = Get-Content -Raw -LiteralPath $inventory | ConvertFrom-Json
    $renderAdapter = @($adapterInventory | Where-Object {
        $_.Vendor -eq 4318 -and !$_.Software
    } | Sort-Object Index | Select-Object -First 1)
    if (!$renderAdapter) { throw 'No NVIDIA render adapter is available for WGC.' }
    $AdapterIndex = [int]$renderAdapter.Index
    $nativeIdd = Get-CimInstance Win32_VideoController | Where-Object {
        $_.Status -eq 'OK' -and
        $_.Name -match 'Virtual Display Driver|CloudGaming VDD' -and
        $_.CurrentHorizontalResolution -eq $PilotWidth -and
        $_.CurrentVerticalResolution -eq $PilotHeight -and
        $_.CurrentRefreshRate -eq 60
    } | Select-Object -First 1
    if (!$nativeIdd) {
        throw "No active ${PilotWidth}x${PilotHeight}@60 IDD output is verified."
    }
    Add-Type -AssemblyName System.Windows.Forms
    $desktop = [Windows.Forms.Screen]::PrimaryScreen
    if ($desktop.Bounds.Width -ne $PilotWidth -or
            $desktop.Bounds.Height -ne $PilotHeight) {
        $observed = @([Windows.Forms.Screen]::AllScreens | ForEach-Object {
            "$($_.DeviceName)=$($_.Bounds.Width)x$($_.Bounds.Height)"
        }) -join ','
        throw "The developer primary desktop is not ${PilotWidth}x${PilotHeight} ($observed)."
    }
    Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QADeveloperMonitor {
    [DllImport("user32.dll")] static extern IntPtr GetDesktopWindow();
    [DllImport("user32.dll")] static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);
    public static long Primary() { return MonitorFromWindow(GetDesktopWindow(), 0).ToInt64(); }
}
'@
    $monitorHandle = [QADeveloperMonitor]::Primary()
    if ($monitorHandle -eq 0) { throw 'The developer desktop monitor is unavailable.' }
    if ($DeveloperCapture -eq 'dxgi') {
        $capture = @('capture-api=dxgi',
            "monitor-handle=$monitorHandle",'show-cursor=true')
    } else {
        $capture = @('capture-api=wgc',"adapter=$AdapterIndex",
            "monitor-handle=$monitorHandle",'show-cursor=true')
    }
    $source = @('d3d11screencapturesrc') + $capture + @(
        '!', "video/x-raw(memory:D3D11Memory),width=$PilotWidth,height=$PilotHeight,framerate=60/1")
    # Low-latency stream: capture the verified virtual desktop at its native
    # size and hand NVENC a 1080p NV12 surface. With a 1920x1080 desktop the
    # whole path stays native 1080p, without a 1440p downscale step.
    $encodedWidth = 1920
    $encodedHeight = 1080
    $conversion = @('!', 'd3d11convert', '!',
        "video/x-raw(memory:D3D11Memory),format=NV12,width=$encodedWidth,height=$encodedHeight")
    $PatternWindowPid = 0
    Write-CatalogSenderLog (
        'DEVELOPER_DESKTOP_READY capture=' + $DeveloperCapture + ' monitor=' +
        $monitorHandle + ' ' + $PilotWidth + 'x' + $PilotHeight + '@60')
    Trace-Startup 'developer-desktop-ready'
} elseif ($GtaEnhanced) {
    . (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
    & (Join-Path $PSScriptRoot 'Test-QAGraphics.ps1') -TopologyOnly
    Trace-Startup 'graphics-ready'
    $inventory = Join-Path $env:TEMP 'cloudgaming-qa-graphics.json'
    $adapterInventory = Get-Content -Raw -LiteralPath $inventory | ConvertFrom-Json
    $nvidia = @($adapterInventory | Where-Object {
        $_.Vendor -eq 4318 -and ($_.Outputs | Where-Object {$_.Attached -and $_.Width -eq $PilotWidth -and $_.Height -eq $PilotHeight})
    })
    if ($CustomerPhase -and !$UseWindowAdapter -and !$nvidia.Count) {
        $outputs = @($adapterInventory | Where-Object { $_.Vendor -eq 4318 -and !$_.Software } |
            ForEach-Object { $_.Outputs } | Where-Object Attached)
        if ($outputs.Count -ne 1) { throw 'Expected one active NVIDIA customer display.' }
        $displayModeSource = @'
using System;
using System.Runtime.InteropServices;
public static class CustomerDisplayMode {
    [StructLayout(LayoutKind.Explicit, Size=220, CharSet=CharSet.Unicode)]
    public struct Mode {
        [FieldOffset(68)] public short Size;
        [FieldOffset(72)] public int Fields;
        [FieldOffset(168)] public int Depth;
        [FieldOffset(172)] public int Width;
        [FieldOffset(176)] public int Height;
        [FieldOffset(184)] public int Refresh;
    }
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern bool EnumDisplaySettings(string name, int index, ref Mode mode);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern int ChangeDisplaySettingsEx(string name, ref Mode mode, IntPtr window, int flags, IntPtr parameter);
    public static bool SetGolden(string name) {
        for (int i=0; i<1024; i++) {
            var mode = new Mode { Size = 220 };
            if (!EnumDisplaySettings(name, i, ref mode)) return false;
            if (mode.Width != __WIDTH__ || mode.Height != __HEIGHT__ || mode.Depth != 32 || mode.Refresh != 60) continue;
            mode.Fields = 0x005C0000;
            return ChangeDisplaySettingsEx(name, ref mode, IntPtr.Zero, 2, IntPtr.Zero) == 0 &&
                ChangeDisplaySettingsEx(name, ref mode, IntPtr.Zero, 0, IntPtr.Zero) == 0;
        }
        return false;
    }
}
'@
        $displayModeSource = $displayModeSource.Replace('__WIDTH__',[string]$PilotWidth).Replace('__HEIGHT__',[string]$PilotHeight)
        Add-Type $displayModeSource
        if (![CustomerDisplayMode]::SetGolden($outputs[0].Name)) {
            Trace-Startup 'display-mode-unavailable'
            throw "The customer console could not select ${PilotWidth}x${PilotHeight} at 60 Hz."
        }
        Start-Sleep -Milliseconds 500
        & (Join-Path $PSScriptRoot 'Test-QAGraphics.ps1') -TopologyOnly
        $adapterInventory = Get-Content -Raw -LiteralPath $inventory | ConvertFrom-Json
        $nvidia = @($adapterInventory | Where-Object {
            $_.Vendor -eq 4318 -and ($_.Outputs | Where-Object {$_.Attached -and $_.Width -eq $PilotWidth -and $_.Height -eq $PilotHeight})
        })
        Trace-Startup 'customer-display-applied'
    }
    if ($UseWindowAdapter) {
        Import-Module 'C:\ProgramData\CloudGamingV2\DisplayConfig\DisplayConfig.psd1' -Force
        $nativeDisplay = Get-DisplayInfo | Where-Object {
            $_.Active -and $_.Mode.Width -eq $PilotWidth -and
            $_.Mode.Height -eq $PilotHeight -and $_.Mode.RefreshRate -eq 60 -and
            $_.DisplayName -match 'VDD by MTT|Virtual Display Driver|CloudGaming VDD'
        } | Select-Object -First 1
        $renderAdapter = @($adapterInventory | Where-Object {
            $_.Vendor -eq 4318 -and !$_.Software
        } | Sort-Object Index | Select-Object -First 1)
        if (!$renderAdapter) { throw 'No NVIDIA render adapter is available for WGC.' }
        $AdapterIndex = [int]$renderAdapter.Index
    }
    if (-not $UseWindowAdapter) {
        if ($nvidia.Count -ne 1) { throw "The required ${PilotWidth}x${PilotHeight} NVIDIA output is not verified." }
        $AdapterIndex = [int]$nvidia[0].Index
    } elseif (-not ($adapterInventory.Outputs | Where-Object {
        $_.Attached -and $_.Width -eq $PilotWidth -and $_.Height -eq $PilotHeight
    })) {
        # IddCx adapters are intentionally absent from DXGI adapter enumeration.
        # Verify the native CCD mode and let WGC resolve
        # the rendering adapter from the approved window (-UseWindowAdapter).
        $nativeIdd = Get-CimInstance Win32_VideoController | Where-Object {
            $_.Status -eq 'OK' -and
            $_.Name -match 'Virtual Display Driver|CloudGaming VDD' -and
            $_.CurrentHorizontalResolution -eq $PilotWidth -and
            $_.CurrentVerticalResolution -eq $PilotHeight -and
            $_.CurrentRefreshRate -eq 60
        } | Select-Object -First 1
        if (!$nativeDisplay -or !$nativeIdd) {
            throw "No active ${PilotWidth}x${PilotHeight} IDD output is verified."
        }
        $renderAdapter = @($adapterInventory | Where-Object {
            $_.Vendor -eq 4318 -and !$_.Software
        } | Sort-Object Index | Select-Object -First 1)
        if (!$renderAdapter) { throw 'No NVIDIA render adapter is available for WGC.' }
        $AdapterIndex = [int]$renderAdapter.Index
        Write-CatalogSenderLog (
            'NATIVE_IDD_READY ' + $nativeIdd.Name + ' adapter=' + $AdapterIndex + ' ' +
            $nativeIdd.CurrentHorizontalResolution + 'x' +
            $nativeIdd.CurrentVerticalResolution + '@' +
            $nativeIdd.CurrentRefreshRate)
    }
    Write-CatalogSenderLog 'GRAPHICS_READY'
    $game = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
    if ($CustomerPhase) {
        . (Join-Path $PSScriptRoot 'Get-CustomerStreamWindow.ps1')
        $target = Get-CustomerStreamWindow -Stage $CustomerPhase -Focus -AppId $CustomerAppId
        if (!$target) { throw 'No approved customer window in the foreground.' }
        if ($PilotWidth -eq 2560 -and $PilotHeight -eq 1440) {
            Add-Type -AssemblyName System.Windows.Forms
            Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QACustomerWindowPlacement {
    [StructLayout(LayoutKind.Sequential)]
    public struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll", SetLastError=true)]
    static extern bool SetWindowPos(IntPtr window, IntPtr after,
        int x, int y, int width, int height, uint flags);
    public static bool FitClient(IntPtr window, int x, int y, int width, int height) {
        Rect client, outer;
        if (!GetClientRect(window, out client) || !GetWindowRect(window, out outer)) return false;
        int borderX = (outer.Right - outer.Left) - (client.Right - client.Left);
        int borderY = (outer.Bottom - outer.Top) - (client.Bottom - client.Top);
        return SetWindowPos(window, IntPtr.Zero, x - client.Left, y - client.Top,
            width + borderX, height + borderY, 0x0040);
    }
}
'@
            if (!$nativeDisplay) { throw 'The native 1440p customer display is unavailable.' }
            $bounds = [pscustomobject]@{
                X = $nativeDisplay.Position.x
                Y = $nativeDisplay.Position.y
                Width = $nativeDisplay.Mode.Width
                Height = $nativeDisplay.Mode.Height
            }
            if (![QACustomerWindowPlacement]::FitClient($target.Handle,
                    $bounds.X, $bounds.Y, $bounds.Width, $bounds.Height)) {
                throw 'The customer window could not be resized to native 1440p.'
            }
            Start-Sleep -Milliseconds 750
            $target = Get-CustomerStreamWindow -Stage $CustomerPhase -Focus -AppId $CustomerAppId
            if (!$target) { throw 'The native 1440p customer window was lost.' }
        }
        Write-CatalogSenderLog ('WINDOW_READY title=' + $target.Title)
        Trace-Startup 'authorized-window-ready'
        $window = @($target.Process)
        if ($CustomerAppId -ne 3240220 -and $CustomerPhase -eq 'game') {
            $game = [QAGameImage]::Path($target.Process.Id)
        }
    } elseif ($SyntheticPattern) {
        # The WGC monitor path does not expose an IddCx output as a capturable
        # compositor surface on this driver. Capture the verified renderer
        # window and include its client surface explicitly.
        $capture = @('capture-api=wgc',
            "window-handle=$($handle.ToInt64())",'window-capture-mode=client',
            'show-cursor=true')
    } else {
        $window = @(Get-Process -Name GTA5_Enhanced -ErrorAction SilentlyContinue | Where-Object {
        [QAGameImage]::Path($_.Id) -eq $game -and $_.SessionId -eq (Get-Process -Id $PID).SessionId -and $_.MainWindowHandle
    })
    }
    if ($window.Count -ne 1) { throw 'The GTA Enhanced window is unavailable.' }
    $PatternWindowPid = $window[0].Id
    if ($CustomerPhase -ne 'auth') {
    $signature = Get-AuthenticodeSignature -LiteralPath $game
    $publisher = if ($CustomerAppId -in @(730,570)) {
        '(?:^|,\s*)(?:CN|O)=Valve\b'
    } elseif ($CustomerAppId -eq 1091500) {
        '(?:^|,\s*)(?:CN|O)="?CD PROJEKT'
    } elseif ($CustomerAppId -eq 990080) {
        '(?:^|,\s*)(?:CN|O)="?(?:Warner Bros|WB Games)'
    } elseif ($CustomerAppId -eq 2357570) {
        '(?:^|,\s*)(?:CN|O)="?(?:Blizzard Entertainment|Blizzard)'
    } elseif ($CustomerAppId -eq 578080) {
        '(?:^|,\s*)(?:CN|O)="?(?:KRAFTON|PUBG Corporation)'
    } elseif ($CustomerAppId -eq 236390) {
        '(?:^|,\s*)(?:CN|O)="?Gaijin'
    } elseif ($CustomerAppId -eq 230410) {
        '(?:^|,\s*)(?:CN|O)="?Digital Extremes'
    } else {
        'Rockstar|Take-Two'
    }
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch $publisher) {
        throw 'Unexpected game executable signature.'
    }
    Trace-Startup 'signature-valid'
    $hardwareLuids = @($adapterInventory | Where-Object {
        $_.Vendor -eq 4318 -and -not $_.Software
    } | ForEach-Object Luid)
    if ($CustomerPhase -eq 'game') {
        # The menu can render a frame between cooked counter samples and then
        # sit idle. Cumulative engine time proves which adapter rendered it.
        $engineFilter = "Name LIKE 'pid_${PatternWindowPid}_%' AND Name LIKE '%engtype_3D'"
        $hardwareVerified = $false
        for ($sample = 0; $sample -lt 75; $sample++) {
            $currentWindow = Get-Process -Id $PatternWindowPid -ErrorAction SilentlyContinue
            if (!$currentWindow -or $currentWindow.HasExited) {
                throw 'GTA exited before hardware rendering was confirmed.'
            }
            $currentWindow.Refresh()
            if ($currentWindow.MainWindowTitle -match '^\s*ERR_' -or
                    $currentWindow.MainWindowTitle -match '(?i)(not responding|has stopped working|crash|fatal error)') {
                throw ('GTA opened a terminal error window: ' + $currentWindow.MainWindowTitle)
            }
            $activeEngines = @(Get-CimInstance Win32_PerfRawData_GPUPerformanceCounters_GPUEngine -Filter $engineFilter |
                Where-Object { $_.RunningTime -gt 0 })
            $luids = @($activeEngines | ForEach-Object {
                if ($_.Name -match '_luid_(0x[0-9a-f]+_0x[0-9a-f]+)_') { $Matches[1] }
            })
            if ($luids.Count -ne $activeEngines.Count -or ($luids | Where-Object { $_ -notin $hardwareLuids })) {
                throw 'GTA reported 3D activity on an unapproved adapter.'
            }
            if ($luids.Count) { $hardwareVerified = $true; break }
            if ($sample -lt 74) { Start-Sleep -Milliseconds 600 }
        }
        if (!$hardwareVerified) { throw 'GTA hardware rendering did not progress within 45 seconds.' }
    } else {
        $hardwareSamples = 0
        # Filter in the provider so unrelated GPU engines are not marshalled to PowerShell.
        $engineFilter = "Name LIKE 'pid_${PatternWindowPid}_%' AND Name LIKE '%engtype_3D' AND UtilizationPercentage > 0"
        $startupSamples = 5
        for ($sample = 0; $sample -lt $startupSamples; $sample++) {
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
            if ($sample -lt ($startupSamples - 1)) { Start-Sleep -Milliseconds 600 }
        }
        if ($hardwareSamples -lt 3) { throw 'GTA hardware rendering is not yet confirmed.' }
    }
    Trace-Startup 'hardware-verified'
    }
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
    $handle = if ($CustomerPhase) { $target.Handle } else { $window.MainWindowHandle }
    $approved = if ($CustomerPhase) {
        # Consent/login CEF windows can lose exact foreground ownership during
        # the native 1440p refit. The observer already pinned this HWND; input
        # revalidates and focuses it again for every event.
        [QAPilotInput]::WindowVisible($handle, $window.Id) -and
            [QAPilotInput]::WindowTitle($handle) -ceq $target.Title
    } elseif ($GtaEnhanced) { [QAGameImage]::Path($window.Id) -eq $game } elseif ($Direct3DPattern) {
        $window.Path -eq $patternExe -and $window.MainWindowTitle -match 'Direct3D|D3D11'
    } else { $window.MainWindowTitle -eq 'CloudGaming WGC test pattern' }
    if (-not $approved -or
            $window.SessionId -eq 0 -or $window.SessionId -ne (Get-Process -Id $PID).SessionId -or
            $handle -eq [IntPtr]::Zero) {
        throw 'The interactive QA pattern window is not available.'
    }
    if (!('QAGtaWindow' -as [type])) {
        Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QAGtaWindow {
    [DllImport("user32.dll")] public static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);
}
'@
    }
    $probeLog = Join-Path $env:TEMP 'cloudgaming-wgc-probe.stderr'
    if ($UseWindowAdapter) {
        $monitor = [QAGtaWindow]::MonitorFromWindow($handle, 0)
        if ($monitor -eq [IntPtr]::Zero) {
            throw 'The approved window is not attached to the virtual monitor.'
        }
        $capture = @('capture-api=wgc',"adapter=$AdapterIndex",
            "monitor-handle=$($monitor.ToInt64())",'show-cursor=true')
    } elseif ($SyntheticPattern) {
        if ($SyntheticDxgi) {
            # DXGI desktop duplication of the session's virtual monitor; the
            # pattern window fills that monitor, so the full-screen duplicate is
            # the authorized pattern surface (no Windows desktop is exposed).
            $monitor = [QAGtaWindow]::MonitorFromWindow($handle, 0)
            if ($monitor -eq [IntPtr]::Zero) {
                throw 'The synthetic pattern is not attached to the virtual monitor.'
            }
            $capture = @('capture-api=dxgi',
                "monitor-handle=$($monitor.ToInt64())",'show-cursor=true')
        } else {
            # Capture the composited full monitor through the patched WGC plugin.
            # MinUpdateInterval is set to 4 ms in the reviewed plugin build.
            $capture = @('capture-api=wgc',
                "window-handle=$($handle.ToInt64())",'window-capture-mode=client',
                'show-cursor=true')
        }
    } else {
        $capture = @('capture-api=wgc',"adapter=$AdapterIndex",
            "window-handle=$($handle.ToInt64())")
    }
    if ($PilotGameOnly -and !$UseWindowAdapter) {
        $showCursor = if ($CustomerPhase -eq 'auth' -or $CustomerAppId -in @(730, 230410, 2357570)) {
            'true'
        } else {
            'false'
        }
        $capture += @('window-capture-mode=client',"show-cursor=$showCursor")
    }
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
    $source = if ($SyntheticDirectSource) {
        @('d3d11testsrc','is-live=true',"adapter=$AdapterIndex",'pattern=snow','!',
          "video/x-raw(memory:D3D11Memory),format=BGRA,width=$PilotWidth,height=$PilotHeight,framerate=60/1")
    } elseif ($SyntheticPattern) {
        # The native renderer owns an exact 2560x1440 client swapchain. Pinning
        # those caps prevents the converter from inheriting a 30 Hz default.
        @('d3d11screencapturesrc') + $capture + @(
            '!', "video/x-raw(memory:D3D11Memory),width=$PilotWidth,height=$PilotHeight,framerate=60/1")
    } else {
        @('d3d11screencapturesrc') + $capture + $capturePacing + @(
            '!', "video/x-raw(memory:D3D11Memory),width=$PilotWidth,height=$PilotHeight,framerate=60/1")
    }
    $conversion = @('!', 'd3d11convert')
    if ($CustomerPhase -eq 'auth') { $conversion += 'add-borders=false' }
    $outputCaps = "video/x-raw(memory:D3D11Memory),format=NV12,width=$PilotWidth,height=$PilotHeight"
    if ($CustomerPhase -eq 'game') { $outputCaps += ',pixel-aspect-ratio=1/1' }
    $conversion += @('!', $outputCaps)
}
$audio = if ($DeveloperDesktop) {
    @('wasapi2src','name=pilot_wasapi','loopback=true','low-latency=true')
} elseif ($GtaEnhanced) {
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
    if ((!$PilotLan -and !$PilotStun) -or !$PilotTrace -or
        (!$PilotDxgi -and !$PilotGameOnly -and !$SyntheticPattern -and !$DeveloperDesktop) -or
        (!$PilotVideoOnly -and !$PilotDirectAudio) -or
        ($PilotGccFollow -and !$DeveloperDesktop) -or
        $PilotVideoKbps -notin @(5000,8000,12000,15000,20000,25000) -or
        $PilotFecPercent -notin @(0,10,20)) {
        throw 'Direct sender requires a reviewed rate, traced GTA and an explicit ICE route.'
    }
    $pipeline = @('-v','webrtcbin','name=direct_sender','bundle-policy=max-bundle')
    if ($PilotStun) { $pipeline += 'stun-server=stun://31.97.46.227:27049' }
    if ($PilotTurnUrl) { $pipeline += "turn-server=$PilotTurnUrl" }
    $directMtu = if ($PilotPlayoutMaxMs -gt 0) { 1192 } else { 1200 }
    $directCaps = 'application/x-rtp,media=video,encoding-name=H264,clock-rate=90000,payload=96,rtcp-fb-transport-cc=(boolean)true'
    if ($PilotPlayoutMaxMs -gt 0) {
        $directCaps += ',extmap-3=(string)http://www.webrtc.org/experiments/rtp-hdrext/playout-delay'
    }
    $transport = @('!','rtph264pay','name=direct_pay',"mtu=$directMtu",'pt=96','config-interval=-1','aggregate-mode=zero-latency',
        '!',$directCaps,
        '!','direct_sender.sink_0')
}
$rawQueue = @('queue')
$encodedQueue = @('queue')
$encoderTune = @()
$encoderPreset = 'p3'
if ($PilotTrace) { $encodedQueue += 'name=pilot_encoded_queue' }
$rate = @('bitrate=15000')
if ($PilotLowDelay) {
    $rawQueue += @('max-size-buffers=2','max-size-bytes=0','max-size-time=0','leaky=downstream')
    $encoderTune = if ($DeveloperDesktop) {
        @('tune=ultra-low-latency')
    } else {
        @('tune=low-latency')
    }
    # Keep the encoded queue small but do NOT leak encoded H.264 (P-frame
    # dependencies). Backpressure instead propagates to the raw queue above,
    # which already uses leaky=downstream to drop old pre-encode frames safely.
    $encodedQueue += @('max-size-buffers=2','max-size-bytes=0','max-size-time=0')
    $targetKbps = if ($PilotVideoKbps) { $PilotVideoKbps } else { 10000 }
    if ($PilotGccFollow -and !$DeveloperDesktop) {
        $targetKbps = [Math]::Min($targetKbps, 5000)
    }
    $rate = @("bitrate=$targetKbps",'rc-mode=cbr','vbv-buffer-size=150')
}
if ($DeveloperDesktop) { $encoderPreset = 'p1' }
$handoff = if ($PilotDirectSender) {
    $traceWhip + $transport
} else {
    @('!') + $encodedQueue + $traceWhip + $transport
}
$encoderName = if ($PilotGccFollow -and !$DeveloperDesktop) {
    'pilot_adaptive_nvenc'
} else {
    'pilot_nvenc'
}
$encoderElement = if ($DeveloperDesktop) { 'mfh264enc' } else { 'nvd3d11h264enc' }
$encoderOptions = if ($DeveloperDesktop) {
    $developerBitrateKbps = if ($PilotVideoKbps) {
        [Math]::Min($PilotVideoKbps, 12000)
    } else {
        12000
    }
    @(
        "name=$encoderName",
        'rc-mode=cbr',
        'low-latency=true',
        'gop-size=60',
        "bitrate=$developerBitrateKbps"
    )
} else {
    @(
        "name=$encoderName",
        "preset=$encoderPreset",
        'bframes=0',
        'rc-lookahead=0',
        'gop-size=60',
        'zerolatency=true'
    ) + $encoderTune + $rate
}
$pipeline += $source + $traceSelected + @(
    '!','tee','name=captured',
    'captured.','!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream','!',
    'fpsdisplaysink','name=capture_rate','video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000',
    'captured.','!') + $rawQueue + $conversion + $traceEncodeIn + @('!',$encoderElement) + $encoderOptions + $traceEncodeOut + @('!', 'h264parse', 'config-interval=-1',
    '!','video/x-h264,stream-format=byte-stream,alignment=au') + $traceParseOut + @('!','tee','name=encoded',
    'encoded.','!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream','!',
    'fpsdisplaysink','name=encode_rate','video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000',
    'encoded.') + $handoff
if (!$PilotVideoOnly) {
    $opus = @('opusenc', "bitrate=$($PilotAudioKbps * 1000)", 'audio-type=generic')
    if ($PilotOpus10ms -or $PilotAudioFrameMs -eq 10) { $opus += 'frame-size=10' }
    $audioTransport = if ($PilotDirectAudio) {
        $audioCaps = 'application/x-rtp,media=audio,encoding-name=OPUS,clock-rate=48000,payload=111'
        if ($PilotPlayoutMaxMs -gt 0) {
            $audioCaps += ',extmap-3=(string)http://www.webrtc.org/experiments/rtp-hdrext/playout-delay'
        }
        @('!', 'rtpopuspay', 'name=direct_audio_pay', 'pt=111', '!',
          $audioCaps, '!', 'direct_sender.sink_1')
    } else { @('!','sender.audio_0') }
    $pipeline += $audio + $traceAudioSource + @('!','audioconvert','!','audioresample','!') + $opus + $traceAudio + $audioTransport
}
if ($PilotTrace -and $CustomerPhase -ne 'auth' -and !$DeveloperDesktop) {
    $pipeline += @('captured.','!','queue','max-size-buffers=2','max-size-time=0','max-size-bytes=0','leaky=downstream',
        '!','d3d11convert','!','video/x-raw(memory:D3D11Memory),format=BGRA,width=64,height=36',
        '!','d3d11download','!','appsink','name=pilot_pixels','emit-signals=true','sync=false','max-buffers=2','drop=true')
}
$env:GST_DEBUG = '3'
$stdout = "$probeLog.stdout"
$program = $launch
if ($PilotDataChannel) {
    if (!$GtaEnhanced -and !$SyntheticPattern -and !$DeveloperDesktop) {
        throw 'The DataChannel requires the verified pilot game or synthetic renderer.'
    }
    $program = "$PSHOME\powershell.exe"
    $description = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($pipeline | Select-Object -Skip 1) -join ' '))
    $receiver = Join-Path $PSScriptRoot $(if ($DeveloperDesktop) {
        'Run-DeveloperDesktop.ps1'
    } else {
        'Run-QAPilotInput.ps1'
    })
    $pipeline = @('-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned','-File',('"' + $receiver + '"'),
        '-Pipeline',$description,'-WhipEndpoint',$Endpoint)
    if ($CustomerPhase -and !$DeveloperDesktop) { $pipeline += @('-CustomerPhase', $CustomerPhase, '-CustomerAppId', [string]$CustomerAppId) }
    if ($PilotGameOnly -and !$DeveloperDesktop) { $pipeline += @('-GameOnlyWindow', [string]$handle.ToInt64()) }
    if ($PilotFecPercent -ge 0) { $pipeline += @('-PilotFecPercent', [string]$PilotFecPercent) }
    if ($PilotVideoKbps) { $pipeline += @('-PilotVideoKbps', [string]$PilotVideoKbps) }
    if ($PilotPlayoutMaxMs -gt 0) { $pipeline += @('-PilotPlayoutMaxMs', [string]$PilotPlayoutMaxMs) }
    if ($PilotSeparateAudioSync -and !$DeveloperDesktop) { $pipeline += '-PilotSeparateAudioSync' }
    if ($PilotLan) { $pipeline += '-PilotLan' }
    if ($PilotWhipVideoUnsynced) { $pipeline += '-PilotWhipVideoUnsynced' }
    if ($PilotTrace) { $pipeline += '-PilotStartupTrace' }
    if ($DeveloperDesktop) {
        $pipeline += '-PilotTelemetry'
    } elseif ($SyntheticPattern) {
        $pipeline += @('-SyntheticPattern', '-PatternWindowPid', [string]$PatternWindowPid)
        if ($SyntheticDirectSource) { $pipeline += '-SyntheticDirectSource' }
    }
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
$displayPulseProcess = $null
$displayPulsePath = Join-Path $env:TEMP 'cloudgaming-developer-display-pulse.ps1'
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
    if ($IceMinPort) {
        $env:PCG_WEBRTC_PORT_MIN = [string]$IceMinPort
        $env:PCG_WEBRTC_PORT_MAX = [string]$IceMaxPort
    }
    $proc = Start-Process -FilePath $program -ArgumentList $pipeline -NoNewWindow -PassThru -RedirectStandardError $probeLog -RedirectStandardOutput $stdout
    Write-CatalogSenderLog ('PIPELINE_STARTED pid=' + $proc.Id)
    Trace-Startup 'sender-started'
    if ($DeveloperDesktop) {
        # The IDD only presents damaged surfaces. A nearly invisible 2x2 window
        # is driven by its own WinForms message loop so WGC delivers a stable
        # 60 FPS on a static desktop without blocking the media supervisor.
        Start-Sleep -Milliseconds 600
        $pulseSource = @'
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$typeSource = @(
    'using System;',
    'using System.Runtime.InteropServices;',
    'using System.Windows.Forms;',
    'public sealed class QADisplayPulseForm : Form {',
    '    [DllImport("winmm.dll")] static extern uint timeBeginPeriod(uint milliseconds);',
    '    [DllImport("winmm.dll")] static extern uint timeEndPeriod(uint milliseconds);',
    '    public static void BeginHighResolutionTimer() { timeBeginPeriod(1); }',
    '    public static void EndHighResolutionTimer() { timeEndPeriod(1); }',
    '    protected override bool ShowWithoutActivation { get { return true; } }',
    '    protected override CreateParams CreateParams {',
    '        get {',
    '            CreateParams cp = base.CreateParams;',
    '            cp.ExStyle |= 0x00000080 | 0x08000000;',
    '            return cp;',
    '        }',
    '    }',
    '}'
) -join "`n"
Add-Type -TypeDefinition $typeSource -ReferencedAssemblies System.Windows.Forms,System.Drawing
[QADisplayPulseForm]::BeginHighResolutionTimer()
$script:pulseForm = New-Object QADisplayPulseForm
$bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$script:pulseForm.FormBorderStyle = 'None'
$script:pulseForm.StartPosition = 'Manual'
$script:pulseForm.ShowInTaskbar = $false
$script:pulseForm.TopMost = $true
$script:pulseForm.Location = New-Object System.Drawing.Point(
    ($bounds.Right - 2), ($bounds.Bottom - 2))
$script:pulseForm.Size = New-Object System.Drawing.Size(2, 2)
$script:pulseForm.BackColor = [System.Drawing.Color]::Black
$script:pulseForm.Opacity = 0.05
$script:pulseState = $false
$script:pulseTimer = New-Object System.Windows.Forms.Timer
$script:pulseTimer.Interval = 8
$script:pulseTimer.add_Tick({
    $script:pulseState = !$script:pulseState
    $script:pulseForm.Opacity = if ($script:pulseState) { 0.10 } else { 0.05 }
})
$script:pulseForm.add_Shown({ $script:pulseTimer.Start() })
$script:pulseForm.add_FormClosed({
    $script:pulseTimer.Stop()
    $script:pulseTimer.Dispose()
    [QADisplayPulseForm]::EndHighResolutionTimer()
})
[System.Windows.Forms.Application]::Run($script:pulseForm)
'@
        [IO.File]::WriteAllText(
            $displayPulsePath, $pulseSource, [Text.UTF8Encoding]::new($false))
        $displayPulseProcess = Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') `
            -ArgumentList @('-NoProfile','-NonInteractive','-WindowStyle','Hidden',
                '-ExecutionPolicy','RemoteSigned','-File',$displayPulsePath) `
            -PassThru -WindowStyle Hidden
        Start-Sleep -Milliseconds 250
    }
} finally {
    if (!$proc -and $stopRequested) { $stopRequested.Dispose() }
    if (!$proc -and $registry) { Remove-Item -LiteralPath $registry -ErrorAction SilentlyContinue }
    if (!$proc -and $displayPulseProcess) {
        if (!$displayPulseProcess.HasExited) {
            Stop-Process -InputObject $displayPulseProcess -Force -ErrorAction SilentlyContinue
        }
        $displayPulseProcess.Dispose()
        $displayPulseProcess = $null
    }
}
$null = $proc.Handle
try {
    $until = [Diagnostics.Stopwatch]::StartNew()
    while ($until.Elapsed.TotalSeconds -lt $DurationSeconds -and -not $proc.WaitForExit(500)) {
        if ($PatternWindowPid) {
            $window.Refresh()
            if ($window.HasExited -or (!$CustomerPhase -and $window.MainWindowHandle -ne $handle)) {
                throw 'The QA pattern window closed.'
            }
            if ($CustomerPhase -eq 'auth' -and
                (![QAPilotInput]::WindowVisible($handle, $window.Id) -or
                 [QAPilotInput]::WindowTitle($handle) -cne $target.Title)) {
                throw 'The authorized customer dialog closed.'
            }
            if ($CustomerPhase -eq 'auth' -and $target.Title -ceq 'Rockstar Games Launcher' -and
                !(Test-CustomerRockstarBootstrap $window.SessionId)) {
                throw 'The GTA Rockstar setup dialog is no longer active.'
            }
            # Keep the verified window stream through transient focus changes.
            # The input controller still requires the exact foreground HWND.
            if ($CustomerPhase -eq 'auth' -and $target.Agreement -and
                !(Test-CustomerSteamAgreementWindow $handle $target.Title $CustomerAppId)) {
                throw 'Steam no longer reports an active Enhanced agreement.'
            }
            if ($CustomerPhase -eq 'auth' -and $target.Login -and
                !(Test-CustomerSteamLoginWindow)) {
                throw 'Steam login surface ended; waiting for the official game launch.'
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
        if (!('QAPilotInput' -as [type])) {
            Add-Type -Path (Join-Path $PSScriptRoot 'QAPilotSendInput.cs')
        }
        foreach ($key in (48..57 + 65..90 + @(13,16,27,32,37,38,39,40))) {
            $null = [QAPilotInput]::Keyboard($key,$false)
        }
        $null = [QAPilotInput]::Pointer(0,0,4)
        $null = [QAPilotInput]::Pointer(0,0,16)
    }
    if ($registry) { Remove-Item -LiteralPath $registry -ErrorAction SilentlyContinue }
    if ($displayPulseProcess) {
        if (!$displayPulseProcess.HasExited) {
            Stop-Process -InputObject $displayPulseProcess -Force -ErrorAction SilentlyContinue
        }
        $displayPulseProcess.Dispose()
        $displayPulseProcess = $null
    }
    if (Test-Path -LiteralPath $displayPulsePath -PathType Leaf) {
        Remove-Item -LiteralPath $displayPulsePath -Force -ErrorAction SilentlyContinue
    }
}
