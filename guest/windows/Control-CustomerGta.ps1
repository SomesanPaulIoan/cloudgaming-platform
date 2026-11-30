[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Start','Stop')][string]$Operation
)
$ErrorActionPreference = 'Stop'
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
if ($games.Count -ne 1 -or $games[0].SessionId -ne $session -or
    [QAGameImage]::Path($games[0].Id) -ne $approved) {
    throw 'Refused to stop an unrecognized GTA process.'
}
if (!$games[0].CloseMainWindow() -or !$games[0].WaitForExit(20000)) {
    throw 'GTA did not complete a graceful shutdown.'
}
