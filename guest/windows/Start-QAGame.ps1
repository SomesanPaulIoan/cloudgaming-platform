# Run only as the unprivileged user on the isolated interactive guest.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet(271590,3240220)][int]$AppId,
    [ValidateRange(15,900)][int]$TimeoutSeconds = 300,
    [string]$ApprovedGameExecutable,
    [string]$PrivateWebRTCGStreamerBin,
    [string]$ReceiptPath
)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -or
        (Get-Process -Id $PID).SessionId -eq 0) {
    throw 'An unprivileged interactive gaming user is required.'
}
$steamPath = Join-Path ${env:ProgramFiles(x86)} 'Steam\steam.exe'
$steam = Get-Item -LiteralPath $steamPath
if ($steam.Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'Unexpected Steam executable.'
}
$signature = Get-AuthenticodeSignature -LiteralPath $steam.FullName
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {
    throw 'The installed Steam executable did not pass Valve signature verification.'
}
$gameNames = @{ 271590 = 'GTA5'; 3240220 = 'GTA5_Enhanced' }
$approved = $null
if ($ApprovedGameExecutable) {
    . (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
    $approved = (Get-Item -LiteralPath $ApprovedGameExecutable).FullName
    if ([IO.Path]::GetFileNameWithoutExtension($approved) -ne $gameNames[$AppId]) {
        throw 'The approved executable does not match this AppID.'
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
Start-Process -FilePath $steam.FullName -WorkingDirectory $steam.DirectoryName -ArgumentList @('-applaunch', $AppId.ToString())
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
                Write-LaunchReceipt 'OFFICIAL_INSTALLER_WAITING'
                $reportedInstaller = $true
            }
        }
    }
    Start-Sleep -Seconds 1
}
if (-not $reportedInstaller) { Write-LaunchReceipt 'GAME_WINDOW_TIMEOUT' }
exit 1
