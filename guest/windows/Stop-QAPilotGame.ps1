# Gracefully close only the GTA process belonging to the pilot console.
$ErrorActionPreference = 'Stop'
$receipt = Join-Path $env:TEMP 'cloudgaming-gta-stop.txt'
trap {
    $_.Exception.Message | Set-Content -LiteralPath $receipt
    exit 1
}
function Write-StopReceipt {
    'GTA_STOPPED' | Set-Content -LiteralPath $receipt
}
. (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$session = (Get-Process -Id $PID).SessionId
if ($identity.Name -notmatch '\\pcgqa$' -or $session -eq 0) { throw 'Pilot console required.' }
$expected = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
$games = @(Get-Process GTA5_Enhanced -ErrorAction SilentlyContinue)
if (!$games.Count) { Write-StopReceipt; exit 0 }
if ($games.Count -ne 1 -or $games[0].SessionId -ne $session -or
    [QAGameImage]::Path($games[0].Id) -ne $expected) { throw 'Unexpected GTA process.' }
$game = $games[0]
if (!$game.CloseMainWindow()) { throw 'GTA did not accept graceful close.' }
if (!$game.WaitForExit(20000)) { throw 'GTA did not close. Pilot cleanup remains pending.' }
Write-StopReceipt
