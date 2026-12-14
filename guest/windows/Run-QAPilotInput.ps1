# Private input client for the verified interactive GTA process.
[CmdletBinding(DefaultParameterSetName='Http')]
param(
    [Parameter(Mandatory,ParameterSetName='Http')]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[A-Za-z0-9_-]{32}/control$')]
    [string]$Endpoint,
    [Parameter(Mandatory,ParameterSetName='DataChannel')]
    [string]$Pipeline,
    [Parameter(Mandatory,ParameterSetName='DataChannel')]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[A-Za-z0-9_-]{32}/whip$')]
    [string]$WhipEndpoint,
    [Parameter(ParameterSetName='DataChannel')]
    [ValidateRange(1,9223372036854775807)]
    [long]$GameOnlyWindow,
    [Parameter(ParameterSetName='DataChannel')]
    [ValidateSet('auth','game')][string]$CustomerPhase,
    [Parameter(ParameterSetName='DataChannel')]
    [ValidateSet(1091500,1174180,990080,271590,3240220,730,570,2357570,578080,236390,230410)][int]$CustomerAppId = 3240220,
    [Parameter(ParameterSetName='DataChannel')]
    [switch]$PilotLan,
    [Parameter(ParameterSetName='DataChannel')]
    [ValidateSet(-1,0,10,20)][int]$PilotFecPercent = -1,
    [Parameter(ParameterSetName='DataChannel')]
    [ValidateSet(0,5000,8000,12000,15000,20000,25000)][int]$PilotVideoKbps = 0,
    [Parameter(ParameterSetName='DataChannel')]
    [ValidateSet(0,20,30)][int]$PilotPlayoutMaxMs = 0,
    [Parameter(ParameterSetName='DataChannel')]
    [switch]$PilotSeparateAudioSync,
    [switch]$PilotWhipVideoUnsynced,
    [Parameter(ParameterSetName='DataChannel')]
    [switch]$PilotStartupTrace,
    [Parameter(ParameterSetName='DataChannel')]
    [switch]$SyntheticPattern,
    [switch]$SyntheticDirectSource,
    [Parameter(ParameterSetName='DataChannel')]
    [ValidateRange(1,4294967295)][long]$PatternWindowPid,
    [Parameter(ParameterSetName='DataChannel')]
    [ValidatePattern('^Local\\CloudGamingPilot-[a-f0-9]{32}$')]
    [string]$PilotStopEvent
)
$ErrorActionPreference = 'Stop'
if ($CustomerAppId -ne 3240220 -and (!$CustomerPhase -or !$GameOnlyWindow)) {
    throw 'Catalog game input requires an isolated customer window.'
}
$inputStartup = [Diagnostics.Stopwatch]::StartNew()
function Trace-InputStartup([string]$Phase) {
    if ($PilotStartupTrace) {
        $path = Join-Path $env:TEMP 'cloudgaming-gta-startup-timing.log'
        Add-Content -LiteralPath $path -Value "$Phase $($inputStartup.ElapsedMilliseconds)"
    }
}
Trace-InputStartup 'input-entry'
. (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
$session = (Get-Process -Id $PID).SessionId
$expected = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if ($SyntheticPattern) {
    if (!$PatternWindowPid) { throw 'Synthetic media requires a fixed renderer process.' }
    $game = Get-Process -Id $PatternWindowPid -ErrorAction Stop
    $handle = $game.MainWindowHandle
    if ($game.HasExited -or $game.MainWindowTitle -notmatch 'Direct3D|D3D11' -or
        $game.Path -notmatch 'QAPatternSwapchain\.exe$' -or $handle -eq [IntPtr]::Zero -or
        $game.SessionId -eq 0 -or $game.SessionId -ne $session) {
        throw 'The synthetic Direct3D renderer window is unavailable.'
    }
} elseif ($CustomerPhase) {
    if (!$GameOnlyWindow) { throw 'Customer input requires a fixed window.' }
    . (Join-Path $PSScriptRoot 'Get-CustomerStreamWindow.ps1')
    $target = Get-CustomerStreamWindow -Stage $CustomerPhase -AppId $CustomerAppId
    if (!$target -or $target.Handle.ToInt64() -ne $GameOnlyWindow) {
        throw 'The customer input window is unavailable.'
    }
    $game = $target.Process
    $handle = $target.Handle
} else {
    if ($session -eq 0 -or $identity.Name -notmatch '\\pcgqa$') { throw 'Pilot console required.' }
    $matches = @(Get-Process GTA5_Enhanced -ErrorAction Stop | Where-Object {
        $_.SessionId -eq $session -and $_.MainWindowHandle -ne 0 -and [QAGameImage]::Path($_.Id) -eq $expected
    })
    if ($matches.Count -ne 1) { throw 'Verified GTA window required.' }
    $game = $matches[0]
    $handle = $game.MainWindowHandle
}
Add-Type @'
using System;
using System.Net;
public sealed class QAInputHttp : WebClient {
    protected override WebRequest GetWebRequest(Uri uri) {
        var req = base.GetWebRequest(uri);
        req.Timeout = 450;
        var http = req as HttpWebRequest;
        if (http != null) { http.ReadWriteTimeout = 450; http.AllowAutoRedirect = false; }
        return req;
    }
}
public static class QAPilotMonitor {
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);
    public static long FromWindow(IntPtr window) {
        return MonitorFromWindow(window, 0).ToInt64();
    }
}
'@
if (-not ('QAPilotInput' -as [type])) { Add-Type -Path (Join-Path $PSScriptRoot 'QAPilotSendInput.cs') }
$description = if ($Pipeline) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Pipeline)) }
if ($SyntheticPattern) {
    $expectedSource = "d3d11screencapturesrc capture-api=wgc window-handle=$($handle.ToInt64()) window-capture-mode=client"
    if ($description -notmatch 'name=direct_sender' -or
        (!$SyntheticDirectSource -and (
        [regex]::Matches($description,'\bd3d11screencapturesrc\b').Count -ne 1 -or
        $description -cnotmatch [regex]::Escape($expectedSource)))) {
        throw 'The synthetic pipeline does not target the verified renderer window.'
    }
} elseif ($GameOnlyWindow) {
    $showCursor = if ($CustomerPhase -eq 'auth' -or $CustomerAppId -in @(730, 230410, 2357570)) {
        'true'
    } else {
        'false'
    }
    $windowSource = "d3d11screencapturesrc capture-api=wgc adapter=-?\d+ window-handle=$GameOnlyWindow window-capture-mode=client show-cursor=$showCursor !"
    $monitorSource = "d3d11screencapturesrc capture-api=wgc adapter=-?\d+ monitor-handle=" +
        [QAPilotMonitor]::FromWindow($handle) + " show-cursor=true !"
    if ($handle.ToInt64() -ne $GameOnlyWindow) { throw 'The verified GTA window changed before startup.' }
    if ([regex]::Matches($description,'\bd3d11screencapturesrc\b').Count -ne 1 -or
        ($description -cnotmatch $windowSource -and $description -cnotmatch $monitorSource)) {
        throw 'The Game-Only pipeline does not target the verified GTA window or monitor.'
    }
    # Activation is a trusted startup step and happens before publishing the offer.
    if (![QAPilotInput]::GameWindowActive($handle,$game.Id)) {
        $shell = New-Object -ComObject WScript.Shell
        $null = $shell.AppActivate($game.Id)
        $null = [QAPilotInput]::TryFocus($handle,$game.Id)
    }
    $authSurfaceReady = $CustomerPhase -eq 'auth' -and
        [QAPilotInput]::WindowVisible($handle,$game.Id) -and
        [QAPilotInput]::WindowTitle($handle) -ceq $target.Title
    if (($CustomerPhase -eq 'auth' -and !$authSurfaceReady) -or
        ($CustomerPhase -ne 'auth' -and ![QAPilotInput]::GameWindowActive($handle,$game.Id))) {
        throw 'The verified customer window is no longer visible and foreground.'
    }
    # The stock plugin can try DXGI when creation of the WGC capture fails.
    # The private deployment directory must be writable only by administrators.
    $privatePlugin = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'CloudGaming Game-Only Capture'
    $plugin = Join-Path $privatePlugin 'gstd3d11.dll'
    $manifest = Join-Path $privatePlugin 'gstd3d11.sha256'
    if (!(Test-Path -LiteralPath $plugin -PathType Leaf) -or
        !(Test-Path -LiteralPath $manifest -PathType Leaf)) {
        throw 'The reviewed Game-Only capture plugin is not installed.'
    }
    $expectedPluginHash = (Get-Content -Raw -LiteralPath $manifest).Trim()
    if ($expectedPluginHash -notmatch '^[a-fA-F0-9]{64}$' -or
        (Get-FileHash -LiteralPath $plugin -Algorithm SHA256).Hash -ne $expectedPluginHash) {
        throw 'Game-Only capture plugin checksum mismatch.'
    }
    $gstreamerRoot = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64', 'Machine')
    if (!$gstreamerRoot) { throw 'The trusted GStreamer installation is unavailable.' }
    $env:GSTREAMER_1_0_ROOT_MSVC_X86_64 = $gstreamerRoot
    $env:GST_PLUGIN_PATH_1_0 = $privatePlugin
    $gstInspect = Join-Path $env:GSTREAMER_1_0_ROOT_MSVC_X86_64 'bin\gst-inspect-1.0.exe'
    $capturePlugin = & $gstInspect d3d11screencapturesrc
    if ($LASTEXITCODE -ne 0 -or
        !($capturePlugin -match ('^\s*Filename\s+' + [regex]::Escape($plugin) + '\s*$'))) {
        throw 'GStreamer did not load the reviewed Game-Only plugin.'
    }
}
$client = $null
$gst = $null
if ($Pipeline) {
    $env:PATH = (Join-Path $env:GSTREAMER_1_0_ROOT_MSVC_X86_64 'bin') + ';' + $env:PATH
    $captureSource = Join-Path $PSScriptRoot 'PilotGst.cs'
    $captureHash = (Get-FileHash -LiteralPath $captureSource -Algorithm SHA256).Hash.ToLowerInvariant()
    $captureAssembly = Join-Path $PSScriptRoot ('PilotGst-' + $captureHash + '.dll')
    if (!(Test-Path -LiteralPath $captureAssembly -PathType Leaf)) {
        throw 'Precompiled Game-Only capture assembly is missing.'
    }
    Add-Type -Path $captureAssembly
    $gst = [PilotGst]::new()
    Trace-InputStartup 'input-compiled'
} else {
    $client = [QAInputHttp]::new()
    $client.Proxy = $null
}
$held = [Collections.Generic.HashSet[int]]::new()
$mouse = 0
$last = -1
$lastMotion = -1
$accepted = 0
$received = 0
$focused = 0
$attempted = 0
$keyPackets = 0
$motionPackets = 0
$buttonTransitions = 0
$buttonDownTicks = @{}
$maxAge = 0
$totalAge = 0
$ageSamples = 0
$activationRequested = $false
$readySent = $false
$cs2Controls = $CustomerPhase -eq 'game' -and $CustomerAppId -eq 730
$maxButtons = if ($cs2Controls) { 7 } else { 3 }
$buttonBits = if ($cs2Controls) { 1,2,4 } else { 1,2 }
$buttonFlags = @{ 1 = 2; 2 = 8; 4 = 32 }
$receipt = Join-Path $env:TEMP "cloudgaming-qa-input-status.txt"
$timing = [Collections.Generic.Queue[object]]::new()
$timingPath = Join-Path $env:TEMP 'cloudgaming-qa-input-timing.json'
$timingLimit = if ($PilotLan) { 2048 } else { 300 }
Remove-Item -LiteralPath $timingPath -ErrorAction SilentlyContinue
Set-Content -LiteralPath $receipt -Value "READY"
function Release-Input {
    foreach ($key in @($held)) {
        if ([QAPilotInput]::Keyboard($key,$false)) { $null = $held.Remove($key) }
    }
    if (($script:mouse -band 1) -and [QAPilotInput]::Pointer(0,0,4)) { $script:mouse = $script:mouse -bxor 1 }
    if (($script:mouse -band 2) -and [QAPilotInput]::Pointer(0,0,16)) { $script:mouse = $script:mouse -bxor 2 }
    if (($script:mouse -band 4) -and [QAPilotInput]::Pointer(0,0,64)) { $script:mouse = $script:mouse -bxor 4 }
    $script:buttonDownTicks.Clear()
}
$stopRequested = if ($PilotStopEvent) { [Threading.EventWaitHandle]::OpenExisting($PilotStopEvent) } else { $null }
try {
    if ($gst) {
        $gst.Start($description, $WhipEndpoint, $PilotWhipVideoUnsynced.IsPresent, $PilotLan.IsPresent,
            $PilotFecPercent, $PilotVideoKbps, $PilotPlayoutMaxMs, $PilotSeparateAudioSync.IsPresent)
        Trace-InputStartup 'input-gst-ready'
        if ($gst.DirectSender) { $timingLimit = 4096 }
    }
    while (!$game.HasExited -and (!$stopRequested -or !$stopRequested.WaitOne(0))) {
        $game.Refresh()
        # Official Steam login and consent dialogs support their native pointer
        # workflow. Login is accepted only while ActiveUser=0. The GTA EULA can
        # occupy the Steam window, so pointer input is restricted to its
        # centered modal and revalidated immediately before every click.
        # Re-evaluate Steam's account state for every input packet. Login
        # surface authorization must end immediately after authentication;
        # the sender then observes and launches the official game surface.
        $loginInteractive = $CustomerPhase -eq 'auth' -and [bool]$target.Login -and
            (Test-CustomerSteamLoginWindow)
        $agreementInteractive = $CustomerPhase -eq 'auth' -and [bool]$target.Agreement
        $authKeyboardOnly = $CustomerPhase -eq 'auth' -and !$loginInteractive -and !$agreementInteractive
        $agreementKeyboardOnly = $CustomerPhase -eq 'auth' -and [bool]$target.Agreement
        if ($GameOnlyWindow) {
            $validWindow = if ($CustomerPhase -eq 'auth') {
                [QAPilotInput]::WindowVisible($handle,$game.Id) -and
                    [QAPilotInput]::WindowTitle($handle) -ceq $target.Title
            } elseif ($CustomerPhase -eq 'game') {
                [QAPilotInput]::WindowVisible($handle,$game.Id)
            } else {
                [QAPilotInput]::GameWindowActive($handle,$game.Id)
            }
            if (!$validWindow) { throw 'Exclusive GTA window is no longer active.' }
        }
        $poll = [Diagnostics.Stopwatch]::StartNew()
        $dequeued = $null
        $jsonTicks = $null
        $visualWatchTicks = $null
        $pointerSendTicks = $null
        $sendInputStart = [long]0
        $sendInputEnd = [long]0
        if ($gst) {
            if ($gst.LeaseLost) { break }
            $errorMessage = $gst.CheckError()
            if ($errorMessage) { throw $errorMessage }
            $gst.PublishProof()
            $control = $gst.LatestControls()
            $motion = $gst.Latest()
            $packet = $null
            if ($control -and $control.AgeMs -lt 350) {
                $packet = $gst.TakeControlUpdate()
                if (!$packet -and $motion -and $motion.Sequence -gt $lastMotion) {
                    $lastMotion = $motion.Sequence
                    if ($motion.AgeMs -le 75 -and $motion.AgeMs + $motion.ProofAgeMs -lt 300) {
                        $packet = $motion
                    }
                }
                if (!$packet) {
                    if (![QAPilotInput]::Foreground($handle,$game.Id)) { Release-Input }
                    $gst.WaitForInput(8)
                    continue
                }
            } elseif ($motion) {
                $lastMotion = $motion.Sequence
            }
            $state = @{seq=-1}
            if ($packet) {
                $dequeued = [Diagnostics.Stopwatch]::GetTimestamp()
                $last = $packet.Sequence - 1
                $state = @{
                    seq=$packet.Sequence; age_ms=$packet.AgeMs
                    keys=@(); buttons=0; dx=0; dy=0; wheel=0
                }
                if ($state.seq -gt $last) {
                    $jsonStart = [Diagnostics.Stopwatch]::GetTimestamp()
                    try {
                        $data = ConvertFrom-Json -InputObject $packet.Json
                        $jsonTicks = [Diagnostics.Stopwatch]::GetTimestamp() - $jsonStart
                        if ($data.keys.Count -le 12 -and $data.buttons -is [int] -and
                            $data.buttons -ge 0 -and $data.buttons -le $maxButtons -and
                            $data.dx -is [int] -and $data.dy -is [int] -and
                            [Math]::Abs([long]$data.dx) -le 2400 -and [Math]::Abs([long]$data.dy) -le 2400) {
                            $state.keys = @($data.keys | Where-Object { $_ -is [int] })
                            $state.buttons = $data.buttons
                            $state.dx = $data.dx
                            $state.dy = $data.dy
                            if ($CustomerPhase -and !$packet.Motion -and
                                $data.absolute.x -is [int] -and $data.absolute.y -is [int] -and
                                $data.absolute.x -ge 0 -and $data.absolute.x -le 10000 -and
                                $data.absolute.y -ge 0 -and $data.absolute.y -le 10000) {
                                $state.absolute = $data.absolute
                                $state.authClick = $CustomerPhase -eq 'auth' -and $data.auth_click -is [bool] -and $data.auth_click
                            }
                            if ($CustomerPhase -and !$packet.Motion -and $data.wheel -is [int] -and
                                [Math]::Abs([long]$data.wheel) -le 480 -and $data.wheel % 120 -eq 0) {
                                $state.wheel = $data.wheel
                            }
                        }
                    } catch {
                        # Treat malformed input as neutral state.
                    }
                }
            }
        } else {
            try { $state = $client.DownloadString($Endpoint) | ConvertFrom-Json }
            catch {
                Release-Input
                if ($_.Exception.InnerException.Response.StatusCode -eq 410) { break }
                Start-Sleep -Milliseconds 100
                continue
            }
        }
        $receivedAt = if ($gst -and $packet) { $packet.ReceivedUtcMs } else { [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() }
        $receiveTick = if ($gst -and $packet) { $packet.ReceiveTick } else { [Diagnostics.Stopwatch]::GetTimestamp() }
        # A stalled GET can return a state that was fresh only when the host read it.
        $ageBound = if ($null -ne $state.age_ms) { [int]$state.age_ms + $poll.ElapsedMilliseconds } else { $null }
        if ($null -ne $ageBound -and $ageBound -ge 350) { $state.seq = -1 }
        if ($state.seq -ge 0) {
            $received++
            if ($state.keys.Count -gt 0 -and (!$gst -or !$packet.Motion)) { $keyPackets++ }
            if ($state.dx -or $state.dy) { $motionPackets++ }
        }
        if ($gst -and !$readySent -and $packet -and !$packet.Motion) {
            # Arm the browser as soon as a valid control packet arrives. The
            # auth window can be visible but not yet foreground; the first
            # browser click focuses the official window, so input-ready must
            # not wait on foreground ownership.
            $deadline = [DateTime]::UtcNow.AddSeconds(3)
            while (-not $gst.ControlOpen -and [DateTime]::UtcNow -lt $deadline) {
                Start-Sleep -Milliseconds 50
            }
            if ($gst.ControlOpen) { $gst.SendInputReady() }
            $readySent = $true
        }
        $authShortcutBlocked = $authKeyboardOnly -and
            @($state.keys | Where-Object {$_ -in @(17,18,91,92)}).Count -gt 0
        $authPointerSafe = $false
        if ($CustomerPhase -eq 'auth' -and $state.seq -ge 0 -and $state.absolute) {
            $authPointerSafe = if ($target.Login) {
                $true
            } else {
                # The reviewed GTA EULA occupies the centered modal; Steam's
                # library, store and settings stay outside this input area.
                $state.absolute.x -ge 1800 -and $state.absolute.x -le 8200 -and
                    $state.absolute.y -ge 1800 -and $state.absolute.y -le 8200
            }
        }
        if (!$GameOnlyWindow -and $state.seq -ge 0 -and !$activationRequested) {
            $activationRequested = $true
            if (![QAPilotInput]::Foreground($handle,$game.Id)) {
                $shell = New-Object -ComObject WScript.Shell
                $null = $shell.AppActivate($game.Id)
                $null = [QAPilotInput]::TryFocus($handle,$game.Id)
            }
        }
        if ($CustomerPhase -eq 'auth' -and $state.seq -gt $last -and $state.absolute -and
            [QAPilotInput]::WindowVisible($handle,$game.Id) -and
            [QAPilotInput]::WindowTitle($handle) -ceq $target.Title -and
            (!$target.Agreement -or (Test-CustomerSteamAgreement -AppId $CustomerAppId)) -and
            ![QAPilotInput]::GameWindowActive($handle,$game.Id)) {
            if (![QAPilotInput]::TryFocusVerifiedWindow($handle,$game.Id)) {
                $shell = New-Object -ComObject WScript.Shell
                $null = $shell.AppActivate($game.Id)
                $null = [QAPilotInput]::TryFocusVerifiedWindow($handle,$game.Id)
            }
        }
        if ($CustomerPhase -eq 'game' -and $state.seq -gt $last -and ($state.buttons -or $state.keys.Count) -and
            [QAPilotInput]::WindowVisible($handle,$game.Id) -and
            ![QAPilotInput]::GameWindowActive($handle,$game.Id)) {
            $restored = [QAPilotInput]::TryFocusVerifiedWindow($handle,$game.Id)
            if ($cs2Controls -and !$restored) {
                $shell = New-Object -ComObject WScript.Shell
                $null = $shell.AppActivate($game.Id)
                $null = [QAPilotInput]::TryFocusVerifiedWindow($handle,$game.Id)
            }
        }
        # The synthetic swapchain is an owned WS_POPUP test window. Its
        # foreground identity can be transient even while SendInput still
        # targets the verified visible renderer. Real customer games remain
        # fail-closed on exact foreground ownership.
        $inFocus = if ($SyntheticPattern) {
            [QAPilotInput]::WindowVisible($handle,$game.Id)
        } else {
            [QAPilotInput]::Foreground($handle,$game.Id)
        }
        if ($CustomerPhase -eq 'auth') {
            $inFocus = $inFocus -and [QAPilotInput]::WindowTitle($handle) -ceq $target.Title
            # CEF does not always return recognizable pixels while unfocused.
            # Reacquire the approved window first, then verify the visible
            # agreement before injecting input. A transient miss drops only
            # the event, so the owner can try the click again.
            if ($inFocus -and $state.seq -ge 0 -and $target.Agreement -and
                ($state.authClick -or $state.buttons -or $state.keys.Count -or $state.wheel)) {
                $inFocus = Test-CustomerSteamAgreementWindow $handle $target.Title $CustomerAppId
            }
        }
        if ($state.seq -ge 0 -and $inFocus) { $focused++ }
        if ($state.seq -lt 0 -or !$inFocus) {
            Release-Input
            $last = [Math]::Max($last,[long]$state.seq)
        } elseif ($state.seq -gt $last) {
            $last = [long]$state.seq
            $injectStart = [Diagnostics.Stopwatch]::GetTimestamp()
            $acceptedBefore = $accepted
            if ($authShortcutBlocked) { Release-Input }
            if ($null -ne $state.age_ms) {
                $maxAge = [Math]::Max($maxAge, [int]$state.age_ms)
                $totalAge += [int]$state.age_ms
                $ageSamples++
            }
            if (!$gst -or !$packet.Motion) {
                foreach ($key in @($held | Where-Object {$_ -notin $state.keys})) {
                    if ([QAPilotInput]::Keyboard($key,$false)) { $null = $held.Remove($key) }
                }
                foreach ($key in $state.keys) {
                    if ($authShortcutBlocked) { continue }
                    if ($agreementKeyboardOnly -and
                            $key -notin @(9,13,27,32,33,34,35,36,37,38,39,40,16)) {
                        continue
                    }
                    $common = $key -in @(8,9,13,16,27,32,37,38,39,40,160,161,162,163) -or
                        $key -in 48..57 -or $key -in 65..90
                    $editing = $CustomerPhase -in @('auth','game') -and
                        $key -in @(46,186,187,188,189,190,191,192,219,220,221,222,226)
                    $gameKey = ($CustomerPhase -eq 'game' -or $SyntheticPattern) -and (
                        $key -in @(12,20,33,34,35,36,45,144,145,164,165,256) -or
                        $key -in 96..107 -or $key -in 109..123)
                    if (!$common -and !$editing -and !$gameKey) { continue }
                    if (!$held.Contains($key) -and
                            ($SyntheticPattern -or [QAPilotInput]::Foreground($handle,$game.Id))) {
                        $attempted++
                        if ([QAPilotInput]::Keyboard($key,$true)) { $null = $held.Add($key); $accepted++ }
                    }
                }
            }
            if ($SyntheticPattern -or [QAPilotInput]::Foreground($handle,$game.Id)) {
                if (!$gst -or !$packet.Motion) {
                    $pointerSafe = if ($authKeyboardOnly) {
                        $false
                    } elseif ($state.absolute) {
                        if ($state.authClick -and $authPointerSafe) {
                            $sent = (!$target.Agreement -or (Test-CustomerSteamAgreement -AppId $CustomerAppId)) -and
                                [QAPilotInput]::ClickClient($handle,$game.Id,$state.absolute.x,$state.absolute.y)
                            if ($sent) { $accepted++ }
                            $sent
                        } elseif ($authPointerSafe) {
                            [QAPilotInput]::PointerAtClientPosition($handle,$game.Id,$state.absolute.x,$state.absolute.y)
                        } else {
                            $false
                        }
                    } else {
                        $CustomerPhase -ne 'auth' -or [QAPilotInput]::PointerInClient($handle,$game.Id,0,0)
                    }
                    if (!$authKeyboardOnly -and $pointerSafe -and
                            $CustomerPhase -and $state.wheel -and
                            [QAPilotInput]::Wheel($state.wheel)) { $accepted++ }
                    foreach ($button in $buttonBits) {
                        if ($authKeyboardOnly) { continue }
                        if (!(($mouse -bxor $state.buttons) -band $button)) { continue }
                        if (!$pointerSafe -and ($state.buttons -band $button)) { continue }
                        $flag = $buttonFlags[$button]
                        if (!($state.buttons -band $button)) { $flag *= 2 }
                        if (!($state.buttons -band $button) -and $buttonDownTicks.ContainsKey($button)) {
                            $elapsed = [Diagnostics.Stopwatch]::GetTimestamp() - $buttonDownTicks[$button]
                            $minimum = [Diagnostics.Stopwatch]::Frequency * 35 / 1000
                            if ($elapsed -lt $minimum) {
                                Start-Sleep -Milliseconds ([Math]::Ceiling(($minimum - $elapsed) * 1000 / [Diagnostics.Stopwatch]::Frequency))
                            }
                        }
                        if ([QAPilotInput]::Pointer(0,0,$flag)) {
                            $mouse = $mouse -bxor $button
                            $accepted++
                            $buttonTransitions++
                            if ($state.buttons -band $button) {
                                $buttonDownTicks[$button] = [Diagnostics.Stopwatch]::GetTimestamp()
                            } else {
                                $buttonDownTicks.Remove($button)
                            }
                        }
                    }
                }
                if (!$authKeyboardOnly -and
                        (!$gst -or $packet.Motion) -and ($state.dx -or $state.dy) -and
                        $null -ne $ageBound -and $ageBound -le 75) {
                    if ($gst -and $CustomerPhase -ne 'auth' -and [Math]::Abs($state.dx) -ge 150) {
                        $watchStart = [Diagnostics.Stopwatch]::GetTimestamp()
                        $gst.WatchVisual($last)
                        $visualWatchTicks = [Diagnostics.Stopwatch]::GetTimestamp() - $watchStart
                    }
                    if (!$gst -or ($packet.AgeMs -le 75 -and $packet.AgeMs + $packet.ProofAgeMs -lt 300)) {
                        $sendStart = [Diagnostics.Stopwatch]::GetTimestamp()
                        if ($CustomerPhase -eq 'auth') {
                            $sent = [QAPilotInput]::PointerInClient($handle,$game.Id,$state.dx,$state.dy)
                        } elseif ($null -ne $visualWatchTicks) {
                            $sent = [QAPilotInput]::TimedPointer($state.dx,$state.dy,1,[ref]$sendInputStart,[ref]$sendInputEnd)
                        } else {
                            $sent = [QAPilotInput]::Pointer($state.dx,$state.dy,1)
                        }
                        if ($sent) { $accepted++ }
                        $pointerSendTicks = [Diagnostics.Stopwatch]::GetTimestamp() - $sendStart
                    }
                }
            }
            $injectEnd = [Diagnostics.Stopwatch]::GetTimestamp()
            if ($CustomerPhase -ne 'auth') {
            $timing.Enqueue(@{
                seq=$last; receivedUtcMs=$receivedAt; gatewayAgeUpperMs=if(!$gst){$ageBound}else{$null}
                receiveMonoMs=1000.0*$receiveTick/[Diagnostics.Stopwatch]::Frequency
                injectStartMonoMs=1000.0*$injectStart/[Diagnostics.Stopwatch]::Frequency
                injectEndMonoMs=1000.0*$injectEnd/[Diagnostics.Stopwatch]::Frequency
                inputProofAgeMs=if($gst){$packet.ProofAgeMs}else{$null}
                receiveToMailboxMs=if($gst -and $dequeued){1000.0*($packet.MailboxTick-$receiveTick)/[Diagnostics.Stopwatch]::Frequency}else{$null}
                mailboxToDequeueMs=if($gst -and $dequeued){1000.0*($dequeued-$packet.MailboxTick)/[Diagnostics.Stopwatch]::Frequency}else{$null}
                receiveToDequeueMs=if($dequeued){1000.0*($dequeued-$receiveTick)/[Diagnostics.Stopwatch]::Frequency}else{$null}
                jsonDecodeMs=if($null -ne $jsonTicks){1000.0*$jsonTicks/[Diagnostics.Stopwatch]::Frequency}else{$null}
                dequeueToInjectStartMs=if($dequeued){1000.0*($injectStart-$dequeued)/[Diagnostics.Stopwatch]::Frequency}else{$null}
                visualWatchMs=if($null -ne $visualWatchTicks){1000.0*$visualWatchTicks/[Diagnostics.Stopwatch]::Frequency}else{$null}
                pointerSendMs=if($null -ne $pointerSendTicks){1000.0*$pointerSendTicks/[Diagnostics.Stopwatch]::Frequency}else{$null}
                sendInputStartMonoMs=if($sendInputStart){1000.0*$sendInputStart/[Diagnostics.Stopwatch]::Frequency}else{$null}
                sendInputEndMonoMs=if($sendInputEnd){1000.0*$sendInputEnd/[Diagnostics.Stopwatch]::Frequency}else{$null}
                receiveToInjectStartMs=1000.0*($injectStart-$receiveTick)/[Diagnostics.Stopwatch]::Frequency
                receiveToInjectEndMs=1000.0*($injectEnd-$receiveTick)/[Diagnostics.Stopwatch]::Frequency
                accepted=$accepted-$acceptedBefore
                keyCount=$state.keys.Count
                buttons=$state.buttons
                buttonsHeld=$mouse
                pointerAbsolute=if($state.absolute){"$($state.absolute.x),$($state.absolute.y)"}else{$null}
                hasMotion=($state.dx -ne 0 -or $state.dy -ne 0)
            })
            if ($timing.Count -gt $timingLimit) { $null = $timing.Dequeue() }
            }
        }
        if ($gst) { $gst.WaitForInput(2) }
        else { Start-Sleep -Milliseconds 24 }
    }
} finally {
    Release-Input
    if ($stopRequested) { $stopRequested.Dispose() }
    if ($client) { $client.Dispose() }
    $meanAge = if ($ageSamples) { [Math]::Round($totalAge / $ageSamples, 1) } else { $null }
    if ($CustomerPhase -ne 'auth') {
        ConvertTo-Json -InputObject @($timing.ToArray()) -Compress | Set-Content -LiteralPath $timingPath
    }
    Set-Content -LiteralPath $receipt -Value ("RELEASED accepted=$accepted attempted=$attempted received=$received focused=$focused keyPackets=$keyPackets motionPackets=$motionPackets buttonTransitions=$buttonTransitions inputQueueSamples=$ageSamples inputQueueMeanMs=$meanAge inputQueueMaxMs=$maxAge")
    if ($gst) {
        $gst.Dispose()
        # Persist only timing identifiers before the portable Windows profile
        # is detached. No input text, credentials or frame pixels are copied.
        $timingDirectory = 'C:\ProgramData\CloudGamingPatternQA\latest'
        $null = [IO.Directory]::CreateDirectory($timingDirectory)
        foreach ($source in @(
                (Join-Path $env:TEMP 'cloudgaming-gta-pipeline-timing.log'),
                $timingPath)) {
            if (Test-Path -LiteralPath $source -PathType Leaf) {
                Copy-Item -LiteralPath $source -Destination (
                    Join-Path $timingDirectory ([IO.Path]::GetFileName($source))) -Force
            }
        }
    }
}
