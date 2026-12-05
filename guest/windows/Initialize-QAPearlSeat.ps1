#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$StagedMiner,
    [Parameter(Mandatory)][string]$PrivateConfig,
    [ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$IdleUser
)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramData 'CloudGamingV2'
$minerDir = Join-Path $root 'Pearl'
$target = Join-Path $minerDir 'miner.exe'
$hash = 'cb28b6da97fc762aa62c54ea876217e136dcd2f3278157a6ebf02f4dc7ecf086'
if ((Get-FileHash -LiteralPath $StagedMiner -Algorithm SHA256).Hash -ne $hash) {
    throw 'Staged Pearl binary does not match the verified release.'
}
$config = Get-Content -Raw -LiteralPath $PrivateConfig | ConvertFrom-Json
if ($config.proxy -ne 'global.pearlfortune.org:443' -or $config.address -cnotmatch '^[A-Za-z0-9]{30,120}$' -or
        $config.worker -cnotmatch '^[A-Za-z0-9_.-]{1,80}$') {
    throw 'Unexpected Pearl configuration.'
}
if (Test-Path -LiteralPath $root) {
    $allowed = @('Packages', 'windows-11-pro-bootstrap.ready')
    $unexpected = @(Get-ChildItem -LiteralPath $root -Force |
        Where-Object { $_.Name -notin $allowed })
    if ($unexpected.Count) {
        throw ('Seat directory already contains runtime state: ' +
            (($unexpected | ForEach-Object Name) -join ', '))
    }
}
if ($IdleUser) {
    $idle = Get-LocalUser -Name $IdleUser
    if (!$idle.Enabled -or $idle.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {
        throw 'Expected a limited idle mining account.'
    }
}
if (!$IdleUser) {
    $service = New-Object -ComObject 'Schedule.Service'
    $service.Connect()
    $parent = $service.GetFolder('\')
    $null = $parent.CreateFolder('CloudGamingV2', 'D:P(A;OICI;GA;;;SY)(A;OICI;GA;;;BA)(A;OICI;GRGX;;;LS)')
}
New-Item -ItemType Directory -Path $root -Force | Out-Null
& icacls.exe $root '/inheritance:r' '/grant:r' '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-19:(OI)(CI)RX' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Unable to restrict the seat directory.' }
New-Item -ItemType Directory -Path $minerDir | Out-Null
Copy-Item -LiteralPath $StagedMiner -Destination $target
if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $hash) {
    throw 'Installed Pearl binary hash mismatch.'
}
if ($IdleUser) {
    $null = New-Item -ItemType Directory -Path (Join-Path $root 'PearlRuns')
    & icacls.exe $root '/grant:r' ('*'+$idle.SID.Value+':(OI)(CI)RX') | Out-Null
    if ($LASTEXITCODE) { throw 'Unable to allow the idle account to run the approved miner.' }
    Copy-Item -LiteralPath $PrivateConfig -Destination (Join-Path $root 'pearl-private.json')
    $idleScripts = 'C:\Program Files\CloudGaming\Idle'
    $null = New-Item -ItemType Directory -Path $idleScripts
    & icacls.exe $idleScripts '/inheritance:r' '/grant:r' '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' `
        ('*'+$idle.SID.Value+':(OI)(CI)RX') | Out-Null
    if ($LASTEXITCODE) { throw 'Unable to protect the idle runner directory.' }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Start-WarmPearl.ps1') -Destination $idleScripts
    Write-Output 'PEARL_INTERACTIVE_STAGED'
    return
}
# Direct invocation without the upstream batch file, which restarts its child.
# The wallet and worker name are never printed.
$arguments = "--proxy $($config.proxy) --address $($config.address) --worker $($config.worker) --gpu-devices 0"
$action = New-ScheduledTaskAction -Execute $target -Argument $arguments -WorkingDirectory $minerDir
$principal = New-ScheduledTaskPrincipal -UserId 'S-1-5-19' -LogonType ServiceAccount -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Disable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskPath '\CloudGamingV2\' -TaskName 'Pearl-QA' -Action $action -Principal $principal -Settings $settings | Out-Null
if ((Get-ScheduledTask -TaskPath '\CloudGamingV2\' -TaskName 'Pearl-QA').State -ne 'Disabled') {
    throw 'Pearl must be disabled immediately after installation.'
}
Write-Output 'PEARL_STAGED_DISABLED'
