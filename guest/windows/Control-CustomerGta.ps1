[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Start','Stop')][string]$Operation,
    [switch]$ForceClose
)
$ErrorActionPreference = 'Stop'
if ($ForceClose -and $Operation -ne 'Stop') { throw 'Forced closure requires Stop.' }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
$session = (Get-Process -Id $PID).SessionId
if ($identity.Name -notmatch '\\pcg-[a-z0-9]{1,16}$' -or $session -eq 0 -or
    $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Only the limited interactive customer seat may control GTA.'
}
$approved = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
if ($Operation -eq 'Start') {
    & (Join-Path $PSScriptRoot 'Start-QAGame.ps1') -AppId 3240220 -ApprovedGameExecutable $approved
    exit $LASTEXITCODE
}
. (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
$games = @(Get-Process GTA5_Enhanced -ErrorAction SilentlyContinue)
if (!$games.Count) { exit 0 }
if ($games.Count -ne 1 -or $games[0].SessionId -ne $session) {
    throw 'Refused to stop an unrecognized GTA process.'
}
$game = $games[0]
# Hold the process handle across identity verification and closure.
$null = $game.Handle
if ($game.HasExited) { exit 0 }
if ([QAGameImage]::Path($game.Id) -ne $approved) {
    throw 'Refused to stop an unrecognized GTA process.'
}
if ($ForceClose) {
    if (!$game.HasExited) { $game.Kill() }
} else {
    $null = $game.CloseMainWindow()
}
if (!$game.WaitForExit(12000)) {
    exit 42
}
