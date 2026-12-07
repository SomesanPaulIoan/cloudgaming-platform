# Run only as the unprivileged user on the isolated interactive guest.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet(1091500,1174180,990080,271590,3240220,730,570,2357570,578080,236390,230410)][int]$AppId,
    [ValidateRange(15,900)][int]$TimeoutSeconds = 300,
    [string]$ApprovedGameExecutable,
    [string]$PrivateWebRTCGStreamerBin,
    [string]$ReceiptPath,
    [switch]$RequireNvidiaOutput
)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -or
        (Get-Process -Id $PID).SessionId -eq 0) {
    throw 'An unprivileged interactive gaming user is required.'
}
$resolver = Join-Path $PSScriptRoot 'Get-CustomerSteamRoot.ps1'
if (Test-Path -LiteralPath $resolver -PathType Leaf) {
    . $resolver
    $steamPath = Join-Path (Get-CustomerSteamRoot) 'steam.exe'
} else {
    $steamPath = Join-Path ${env:ProgramFiles(x86)} 'Steam\steam.exe'
}
$steam = Get-Item -LiteralPath $steamPath
if ($steam.Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'Unexpected Steam executable.'
}
$signature = Get-AuthenticodeSignature -LiteralPath $steam.FullName
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {
    throw 'The installed Steam executable did not pass Valve signature verification.'
}
$gameNames = @{
    1091500 = 'Cyberpunk2077'
    1174180 = 'RDR2'
    990080 = 'HogwartsLegacy'
    271590 = 'GTA5'
    3240220 = 'GTA5_Enhanced'
    730 = 'cs2'
    570 = 'dota2'
    2357570 = 'Overwatch'
    578080 = 'TslGame'
    236390 = 'aces'
    230410 = 'Warframe.x64'
}
$publishers = @{
    1091500 = '(?:^|,\s*)(?:CN|O)="?CD PROJEKT'
    1174180 = '(?:^|,\s*)(?:CN|O)="?(?:Rockstar Games|Take-Two)'
    990080 = '(?:^|,\s*)(?:CN|O)="?(?:Warner Bros|WB Games)'
    271590 = '(?:^|,\s*)(?:CN|O)="?(?:Rockstar Games|Take-Two)'
    3240220 = '(?:^|,\s*)(?:CN|O)="?(?:Rockstar Games|Take-Two)'
    730 = '(?:^|,\s*)(?:CN|O)=Valve\b'
    570 = '(?:^|,\s*)(?:CN|O)=Valve\b'
    2357570 = '(?:^|,\s*)(?:CN|O)="?(?:Blizzard Entertainment|Blizzard)'
    578080 = '(?:^|,\s*)(?:CN|O)="?(?:KRAFTON|PUBG Corporation)'
    236390 = '(?:^|,\s*)(?:CN|O)="?Gaijin'
    230410 = '(?:^|,\s*)(?:CN|O)="?Digital Extremes'
}
$approved = $null
if ($ApprovedGameExecutable) {
    . (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
    $gameFile = Get-Item -LiteralPath $ApprovedGameExecutable
    if ($gameFile.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected game executable.' }
    $approved = $gameFile.FullName
    if ([IO.Path]::GetFileNameWithoutExtension($approved) -ne $gameNames[$AppId]) {
        throw 'The approved executable does not match this AppID.'
    }
    $gameSignature = Get-AuthenticodeSignature -LiteralPath $approved
    if ($gameSignature.Status -ne 'Valid' -or
            $gameSignature.SignerCertificate.Subject -notmatch $publishers[$AppId]) {
        throw 'Unexpected game executable signature.'
    }
}
if ($PrivateWebRTCGStreamerBin -and -not $approved) {
    throw 'Private streaming requires an explicit approved executable.'
}
$session = (Get-Process -Id $PID).SessionId
$timer = [Diagnostics.Stopwatch]::StartNew()
function Write-LaunchReceipt($Stage, $GameProcessId = $null) {
    $receipt = @{stage=$Stage; elapsed_ms=$timer.ElapsedMilliseconds}
    if ($GameProcessId) { $receipt.pid = $GameProcessId }
    $payload = $receipt | ConvertTo-Json -Compress
    if ($ReceiptPath) { Set-Content -LiteralPath $ReceiptPath -Value $payload }
    $payload
}
if ($RequireNvidiaOutput) {
    & (Join-Path $PSScriptRoot 'Test-QAGraphics.ps1')
    $inventory = Get-Content -Raw -LiteralPath (Join-Path $env:TEMP 'cloudgaming-qa-graphics.json') | ConvertFrom-Json
    $outputs = @(foreach ($adapter in $inventory) {
        foreach ($output in $adapter.Outputs) {
            if ($output.Attached) {
                @{adapter=$adapter; output=$output}
            }
        }
    })
    if ($outputs.Count -ne 1 -or $outputs[0].adapter.Vendor -ne 4318 -or
            $outputs[0].adapter.Software -or $outputs[0].adapter.D3D12 -ne '0x00000000' -or
            -not ((($outputs[0].output.Width -eq 1920) -and
                    ($outputs[0].output.Height -eq 1080)) -or
                (($outputs[0].output.Width -eq 2560) -and
                    ($outputs[0].output.Height -eq 1440)))) {
        Write-LaunchReceipt 'NVIDIA_OUTPUT_NOT_READY'
        exit 1
    }
}
$launchArguments = @('-applaunch', $AppId.ToString())
if ($AppId -eq 3240220 -and $approved -and (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'story-mode') -PathType Leaf)) {
    $launchArguments += '-nobattleye'
}
Start-Process -FilePath $steam.FullName -WorkingDirectory $steam.DirectoryName -ArgumentList $launchArguments
$reportedInstaller = $false
while ($timer.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
    $game = Get-Process -Name $gameNames[$AppId] -ErrorAction SilentlyContinue |
        Where-Object { $_.SessionId -eq $session -and $_.MainWindowHandle -ne 0 -and
            (-not $approved -or [QAGameImage]::Path($_.Id) -eq $approved) } |
        Select-Object -First 1
    if ($game) {
        # A window is only a diagnostic signal, never rendering or stream readiness.
        Write-LaunchReceipt 'GAME_WINDOW_OBSERVED' $game.Id
        if ($PrivateWebRTCGStreamerBin) {
            & (Join-Path $PSScriptRoot 'Test-GameCapture.ps1') -GamePid $game.Id -ProcessName $gameNames[$AppId] `
                -GStreamerBin $PrivateWebRTCGStreamerBin -PrivateWebRTC
            exit $LASTEXITCODE
        }
        exit 0
    }
    if ($AppId -eq 3240220 -and $approved -and -not $reportedInstaller) {
        $installer = Join-Path (Split-Path -Parent $approved) 'GTA5_Enhanced_BE.exe'
        $setup = Get-Process -Name GTA5_Enhanced_BE -ErrorAction SilentlyContinue |
            Where-Object { $_.SessionId -eq $session -and [QAGameImage]::Path($_.Id) -eq $installer -and
                $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -eq 'BattlEye Launcher' } |
            Select-Object -First 1
        if ($setup) {
            $setupSignature = Get-AuthenticodeSignature -LiteralPath $installer
            if ($setupSignature.Status -eq 'Valid' -and $setupSignature.SignerCertificate.Subject -match 'Rockstar|Take-Two') {
                Write-LaunchReceipt 'BATTLEYE_WINDOW_OBSERVED'
                $reportedInstaller = $true
            }
        }
    }
    Start-Sleep -Seconds 1
}
Write-LaunchReceipt 'GAME_WINDOW_TIMEOUT'
exit 1
