param([Parameter(Mandatory)][ValidateSet(578080, 236390)][int]$AppId)

$ErrorActionPreference = 'Stop'
if (![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {
    throw 'Anti-cheat provisioning requires the guest provisioning account.'
}

$launchers = @{
    578080 = 'G:\SteamLibrary\steamapps\common\PUBG\TslGame\Binaries\Win64\TslGame_BE.exe'
    236390 = 'G:\SteamLibrary\steamapps\common\War Thunder\aces_BE.exe'
}
$launcher = $launchers[$AppId]
$item = Get-Item -LiteralPath $launcher -Force
if ($item.PSIsContainer -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw "Unexpected anti-cheat launcher path for AppID $AppId."
}
$signature = Get-AuthenticodeSignature -LiteralPath $launcher
if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.Subject -notmatch
        '(?:^|,\s*)(?:CN|O)=\s*"?BattlEye Innovations') {
    throw "The AppID $AppId anti-cheat launcher did not pass publisher validation."
}

# The signed, game-supplied launcher performs the official BattlEye service
# installation. This runs as SYSTEM before the limited customer console and
# never bypasses or modifies the anti-cheat mechanism.
$process = Start-Process -FilePath $launcher -ArgumentList @('1', '0') `
    -WorkingDirectory (Split-Path $launcher) -PassThru -WindowStyle Hidden
if (!$process.WaitForExit(120000)) {
    Stop-Process -InputObject $process -Force
    throw "Anti-cheat service provisioning timed out for AppID $AppId."
}
$process.Refresh()
if ($process.ExitCode -ne 0) {
    throw "Anti-cheat service provisioning for AppID $AppId returned $($process.ExitCode)."
}

$service = Get-CimInstance Win32_Service -Filter "Name='BEService'" `
    -ErrorAction SilentlyContinue
$expectedService = 'C:\Program Files (x86)\Common Files\BattlEye\BEService.exe'
if (!$service -or $service.StartName -notmatch '(?i)(?:^|\\)LocalSystem$' -or
        $service.PathName -notmatch [regex]::Escape($expectedService) -or
        !(Test-Path -LiteralPath $expectedService -PathType Leaf)) {
    throw "The AppID $AppId BattlEye service was not installed system-wide."
}
$serviceSignature = Get-AuthenticodeSignature -LiteralPath $expectedService
if ($serviceSignature.Status -ne 'Valid' -or
        $serviceSignature.SignerCertificate.Subject -notmatch
        '(?:^|,\s*)(?:CN|O)=\s*"?BattlEye Innovations') {
    throw 'The installed BattlEye service did not pass publisher validation.'
}
if ((Get-Service -Name 'BEService').Status -ne 'Running') {
    Start-Service -Name 'BEService'
}
for ($attempt = 0; $attempt -lt 20; ++$attempt) {
    if ((Get-Service -Name 'BEService').Status -eq 'Running') { break }
    Start-Sleep -Milliseconds 500
}
if ((Get-Service -Name 'BEService').Status -ne 'Running') {
    throw "The AppID $AppId BattlEye service did not start."
}
'GAME_ANTICHEAT_READY'
