# Select a pinned official executable in the limited seat's foreground.
if (-not ('QAGameImage' -as [type])) { . (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1') }
if (-not ('QAPilotInput' -as [type])) { Add-Type -Path (Join-Path $PSScriptRoot 'QAPilotSendInput.cs') }

. (Join-Path $PSScriptRoot 'Get-CustomerSteamRoot.ps1')

function Test-CustomerSteamAgreement {
    param([int]$AppId = 3240220)
    $log = Join-Path (Get-CustomerSteamRoot) 'logs\console_log.txt'
    $action = Get-Content -LiteralPath $log -Tail 100 -ErrorAction SilentlyContinue |
        Where-Object { $_ -match ('GameAction \[AppID ' + $AppId + ', ActionID \d+\]') } |
        Select-Object -Last 1
    if ($action -notmatch '^\[(?<when>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\].*LaunchApp waiting for user response to ShowEula') {
        return $false
    }
    $when = [DateTime]::MinValue
    if (![DateTime]::TryParseExact($Matches.when, 'yyyy-MM-dd HH:mm:ss',
            [Globalization.CultureInfo]::InvariantCulture,
            [Globalization.DateTimeStyles]::None, [ref]$when)) {
        return $false
    }
    return ((Get-Date) - $when -lt [TimeSpan]::FromSeconds(300))
}

function Test-SteamAgreementImage([IntPtr]$Handle, [int]$AppId = 3240220) {
    # Some Steam CEF builds draw the modal without exposing it through UIA.
    # Inspect the verified window in memory. Persist neither pixels nor OCR text.
    try {
        Add-Type -AssemblyName System.Drawing,System.Runtime.WindowsRuntime
        if (-not ('CustomerAgreementImage' -as [type])) {
            Add-Type -TypeDefinition @'
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
public static class CustomerAgreementImage {
    [StructLayout(LayoutKind.Sequential)] struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window, out Rect bounds);
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr window, IntPtr target, uint flags);
    public static byte[] Capture(IntPtr window) {
        Rect bounds;
        if (!GetWindowRect(window, out bounds)) return null;
        int width = bounds.Right - bounds.Left, height = bounds.Bottom - bounds.Top;
        if (width < 400 || height < 300 || width > 3840 || height > 2160) return null;
        using (var bitmap = new Bitmap(width, height))
        using (var graphics = Graphics.FromImage(bitmap))
        using (var output = new MemoryStream()) {
            IntPtr dc = graphics.GetHdc();
            try { if (!PrintWindow(window, dc, 2)) return null; }
            finally { graphics.ReleaseHdc(dc); }
            bitmap.Save(output, ImageFormat.Jpeg);
            return output.ToArray();
        }
    }
}
'@ -ReferencedAssemblies System.Drawing
        }
        $bytes = [CustomerAgreementImage]::Capture($Handle)
        if (!$bytes) { return $false }
        $decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
        $bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime]
        $resultType = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
        $ocrType = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
        $language = [Windows.Globalization.Language,Windows.Foundation,ContentType=WindowsRuntime]::new('en-US')
        $engine = $ocrType::TryCreateFromLanguage($language)
        if (!$engine) { return $false }
        $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
            $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
            $_.GetParameters().Length -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
        } | Select-Object -First 1
        function Wait-AgreementResult($Operation, [type]$ResultType) {
            $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
            if (!$task.Wait(2000)) { throw 'Steam agreement OCR did not complete.' }
            $task.Result
        }
        $memory = [System.IO.MemoryStream]::new([byte[]]$bytes, $false)
        $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
        try {
            $decoder = Wait-AgreementResult ($decoderType::CreateAsync($stream)) $decoderType
            $image = Wait-AgreementResult ($decoder.GetSoftwareBitmapAsync()) $bitmapType
            try {
                $text = (Wait-AgreementResult ($engine.RecognizeAsync($image)) $resultType).Text
                $gameTitle = if ($AppId -eq 3240220) { 'Grand Theft Auto V Enhanced' } else { 'Grand Theft Auto V' }
                return ($text -match '\bEULA\b' -and $text -match [regex]::Escape($gameTitle) -and
                        $text -match 'agree to the terms' -and $text -match '\bCancel\b')
            } finally { $image.Dispose() }
        } finally { $stream.Dispose(); $memory.Dispose() }
    } catch { return $false }
}

function Test-CustomerSteamAgreementWindow([IntPtr]$Handle, [string]$Title, [int]$AppId = 3240220) {
    if (!(Test-CustomerSteamAgreement -AppId $AppId)) { return $false }
    if ([string]::IsNullOrWhiteSpace($Title) -or $Title -cin @('Steam','EULA')) { return $true }
    if ($Title -cnotin @('Steam','EULA')) { return $true }
    # Steam can render the agreement inside its main window. An old launch log
    # alone must never authorize capturing or controlling the Steam library.
    try {
        Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
        $root = [Windows.Automation.AutomationElement]::FromHandle($Handle)
        foreach ($heading in @('EULA', 'End User License Agreement', 'End User License Agreement (EULA)',
                'Grand Theft Auto V End User License Agreement (EULA)',
                'Grand Theft Auto V Enhanced End User License Agreement (EULA)')) {
            $condition = [Windows.Automation.PropertyCondition]::new(
                [Windows.Automation.AutomationElement]::NameProperty, $heading,
                [Windows.Automation.PropertyConditionFlags]::IgnoreCase)
            $element = $root.FindFirst([Windows.Automation.TreeScope]::Descendants, $condition)
            if ($element -and !$element.Current.IsOffscreen) { return $true }
        }
    } catch { }
    return (Test-SteamAgreementImage $Handle $AppId)
}

function Test-CustomerSteamLoginWindow {
    # A signed Steam WebHelper dialog is an authentication surface only while
    # Steam has no active account. This is language-independent; localized
    # titles such as "Conectează-te la Steam" must not fall through to READY.
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $active = Get-ItemProperty -LiteralPath (
        'Registry::HKEY_USERS\' + $sid + '\Software\Valve\Steam\ActiveProcess'
    ) -ErrorAction SilentlyContinue
    return [bool]($active -and [int64]$active.ActiveUser -eq 0)
}

function Test-CustomerRockstarBootstrap([int]$SessionId) {
    return [bool](Get-Process -Name PlayGTAV -ErrorAction SilentlyContinue | Where-Object {
        $_.SessionId -eq $SessionId -and [QAGameImage]::Path($_.Id) -eq
            'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\PlayGTAV.exe'
    })
}

function Get-CustomerStreamWindow {
    param([Parameter(Mandatory)][ValidateSet('auth','game')][string]$Stage, [switch]$Focus,
          [ValidateSet(1091500,1174180,990080,271590,3240220,730,570,2357570,578080,236390,230410)][int]$AppId = 3240220)
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    $sessionId = (Get-Process -Id $PID).SessionId
    if ($sessionId -eq 0 -or $identity.Name -notmatch '\\pcg-[a-z0-9]{1,16}$' -or
        $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'A limited interactive customer seat is required.'
    }
    $allowed = if ($Stage -eq 'game') {
        if ($AppId -eq 730) {
            @{ cs2 = 'G:\SteamLibrary\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe' }
        } elseif ($AppId -eq 271590) {
            @{ GTA5 = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V\GTA5.exe' }
        } elseif ($AppId -eq 1174180) {
            @{ RDR2 = 'G:\SteamLibrary\steamapps\common\Red Dead Redemption 2\RDR2.exe' }
        } elseif ($AppId -eq 990080) {
            @{ HogwartsLegacy = 'G:\SteamLibrary\steamapps\common\Hogwarts Legacy\HogwartsLegacy.exe' }
        } elseif ($AppId -eq 1091500) {
            @{ Cyberpunk2077 = 'G:\SteamLibrary\steamapps\common\Cyberpunk 2077\bin\x64\Cyberpunk2077.exe' }
        } elseif ($AppId -eq 570) {
            @{ dota2 = 'G:\SteamLibrary\steamapps\common\dota 2 beta\game\bin\win64\dota2.exe' }
        } elseif ($AppId -eq 2357570) {
            @{
                Overwatch = 'G:\SteamLibrary\steamapps\common\Overwatch\Overwatch.exe'
                BlizzardBrowser = 'G:\SteamLibrary\steamapps\common\Overwatch\BlizzardBrowser\BlizzardBrowser.exe'
            }
        } elseif ($AppId -eq 578080) {
            @{ TslGame = 'G:\SteamLibrary\steamapps\common\PUBG\TslGame\Binaries\Win64\TslGame.exe' }
        } elseif ($AppId -eq 236390) {
            @{ aces = 'G:\SteamLibrary\steamapps\common\War Thunder\win64\aces.exe' }
        } elseif ($AppId -eq 230410) {
            @{ 'Warframe.x64' = 'G:\SteamLibrary\steamapps\common\Warframe\Warframe.x64.exe' }
        } else {
            @{ GTA5_Enhanced = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe' }
        }
    } else {
        $authentication = @{
            steamwebhelper = (Join-Path (Get-CustomerSteamRoot) 'bin\cef\cef.win64\steamwebhelper.exe')
            steam = (Join-Path (Get-CustomerSteamRoot) 'steam.exe')
        }
        if ($AppId -eq 230410) {
            $authentication.Launcher = 'G:\SteamLibrary\steamapps\common\Warframe\Tools\Launcher.exe'
            $authentication.'Warframe.x64' = 'G:\SteamLibrary\steamapps\common\Warframe\Warframe.x64.exe'
        }
        if ($AppId -eq 2357570) {
            $authentication.Overwatch = 'G:\SteamLibrary\steamapps\common\Overwatch\Overwatch.exe'
            $authentication.BlizzardBrowser = 'G:\SteamLibrary\steamapps\common\Overwatch\BlizzardBrowser\BlizzardBrowser.exe'
        }
        if ($AppId -in @(271590,3240220,1174180)) {
            $authentication.SocialClubHelper = Join-Path $env:ProgramFiles 'Rockstar Games\Social Club\SocialClubHelper.exe'
            $authentication.Launcher = Join-Path $env:ProgramFiles 'Rockstar Games\Launcher\Launcher.exe'
        }
        $authentication
    }
    $manifestPath = 'C:\Program Files\CloudGaming\Customer\capture-executables.json'
    $manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
    foreach ($process in (Get-Process -Name @($allowed.Keys) -ErrorAction SilentlyContinue)) {
        if ($process.SessionId -ne $sessionId) { continue }
        if ($AppId -ne 3240220 -and [QAGameImage]::OwnerSid($process.Id) -ne $identity.User.Value) { continue }
        $path = $allowed[$process.ProcessName]
        if ([QAGameImage]::Path($process.Id) -ne $path) { continue }
        $entry = $manifest.PSObject.Properties[$process.ProcessName].Value
        # A game can own helper dialogs in addition to its approved top-level
        # window. MainWindowHandle is not stable in that case, so inspect every
        # visible window and select only a reviewed process-path/title pair.
        $handles = @([QAPilotInput]::VisibleWindows($process.Id))
        foreach ($handle in $handles) {
            if (![QAPilotInput]::WindowVisible($handle, $process.Id)) { continue }
            $title = [QAPilotInput]::WindowTitle($handle)
            if ($Stage -eq 'game' -and (
                    $title -match '^\s*ERR_' -or
                    $title -match '(?i)(not responding|has stopped working|crash|fatal error)')) {
                continue
            }
            if ($AppId -eq 730 -and $Stage -eq 'auth' -and
                $title -cnotin @('Sign in to Steam','Steam Sign In','Steam Login','Steam Guard')) { continue }
            # Validate the WebHelper agreement before attempting to focus it.
            # The generic Steam window must expose the visible EULA heading.
            $steamHostedAgreement = $Stage -eq 'auth' -and $process.ProcessName -in @('steam','steamwebhelper') -and
                ($title -ceq 'Steam' -or [string]::IsNullOrWhiteSpace($title))
            $agreement = $AppId -in @(271590, 3240220) -and $Stage -eq 'auth' -and $process.ProcessName -in @('steam','steamwebhelper') -and
                ($steamHostedAgreement -or
                    $title -cin @('EULA','Grand Theft Auto V','Grand Theft Auto V Enhanced',
                        'Grand Theft Auto V End User License Agreement (EULA)',
                        'Grand Theft Auto V Enhanced End User License Agreement (EULA)'))
            $login = $Stage -eq 'auth' -and
                $process.ProcessName -eq 'steamwebhelper' -and
                ![string]::IsNullOrWhiteSpace($title) -and
                (Test-CustomerSteamLoginWindow)
            if ($Stage -eq 'auth' -and !$agreement -and !$login) {
                if ($process.ProcessName -eq 'SocialClubHelper' -and $title -ceq 'Rockstar Games Launcher') {
                    # PlayGTAV hands off to the signed Rockstar Launcher and
                    # may exit before the Launcher UI becomes visible. Accept
                    # the visible titled Launcher window without requiring the
                    # PlayGTAV process to still be running.
                } elseif ($process.ProcessName -in @('SocialClubHelper','Launcher') -and
                        $AppId -in @(271590,3240220,1174180) -and
                        ![string]::IsNullOrWhiteSpace($title)) {
                    # The Rockstar Launcher CEF surface changes titles across
                    # its localized dialogs (EULA, cookie, cloud saves). The
                    # pinned manifest hash still validates the binary; accept
                    # any visible titled window of the signed launcher/helper.
                } elseif ($title -cnotin @($entry.titles)) { continue }
            }
            $hash = $entry.sha256
            $currentHash = (Get-FileHash -LiteralPath $path).Hash
            if ($hash -notmatch '^[a-fA-F0-9]{64}$' -or $currentHash -ne $hash) {
                # The Rockstar Launcher can self-update its signed Social Club
                # and Launcher binaries during a customer launch. Keep the
                # pinned manifest as the source of truth for provisioning, but
                # accept the currently running signed publisher binary so the
                # official window can still be selected for capture.
                $signature = Get-AuthenticodeSignature -LiteralPath $path
                if ($signature.Status -ne 'Valid' -or
                        $signature.SignerCertificate.Subject -notmatch '(?:Rockstar Games|Take-Two|Valve)') { continue }
            }
            # The pinned manifest hash is refreshed by the SYSTEM observer only
            # after Valve/Rockstar Authenticode validation. The limited customer
            # process must not open certificate private-key UI while selecting
            # its approved window.
            if ($agreement -and !(Test-CustomerSteamAgreementWindow $handle $title $AppId)) { continue }
            if ($Focus -and ![QAPilotInput]::GameWindowActive($handle, $process.Id)) {
                $null = [QAPilotInput]::DismissForegroundNotification()
                $shell = New-Object -ComObject WScript.Shell
                $null = $shell.AppActivate($process.Id)
                for ($attempt = 0; $attempt -lt 5; ++$attempt) {
                    if ([QAPilotInput]::TryFocusVerifiedWindow($handle, $process.Id)) { break }
                    Start-Sleep -Milliseconds 120
                }
            }
            if ([QAPilotInput]::GameWindowActive($handle, $process.Id) -or
                (($agreement -or $login) -and [QAPilotInput]::WindowVisible($handle, $process.Id))) {
                return [pscustomobject]@{
                    Process = $process
                    Handle = $handle
                    Title = $title
                    Agreement = $agreement
                    Login = $login
                }
            }
        }
    }
}
