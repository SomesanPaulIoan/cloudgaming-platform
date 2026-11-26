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
Start-Process -FilePath $steam.FullName -WorkingDirectory $steam.DirectoryName -ArgumentList @('-applaunch', $AppId.ToString())
while ($timer.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
    $game = Get-Process -Name $gameNames[$AppId] -ErrorAction SilentlyContinue |
        Where-Object { $_.SessionId -eq $session -and $_.MainWindowHandle -ne 0 -and
            (-not $approved -or $_.Path -eq $approved) } |
        Select-Object -First 1
    if ($game) {
        # A window is only a diagnostic signal, never rendering or stream readiness.
        $receipt = @{ stage = 'GAME_WINDOW_OBSERVED'; pid = $game.Id; elapsed_ms = $timer.ElapsedMilliseconds } |
            ConvertTo-Json -Compress
        if ($ReceiptPath) { Set-Content -LiteralPath $ReceiptPath -Value $receipt }
        $receipt
        if ($PrivateWebRTCGStreamerBin) {
            & (Join-Path $PSScriptRoot 'Test-GameCapture.ps1') -GamePid $game.Id -ProcessName $gameNames[$AppId] `
                -GStreamerBin $PrivateWebRTCGStreamerBin -PrivateWebRTC
            exit $LASTEXITCODE
        }
        exit 0
    }
    Start-Sleep -Seconds 1
}
$receipt = @{stage='GAME_WINDOW_TIMEOUT'; elapsed_ms=$timer.ElapsedMilliseconds} | ConvertTo-Json -Compress
if ($ReceiptPath) { Set-Content -LiteralPath $ReceiptPath -Value $receipt }
$receipt
exit 1
