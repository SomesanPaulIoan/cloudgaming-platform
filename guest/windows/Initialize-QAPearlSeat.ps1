#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$StagedMiner,
    [Parameter(Mandatory)][string]$PrivateConfig
)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramData 'CloudGamingV2'
$minerDir = Join-Path $root 'Pearl'
$target = Join-Path $minerDir 'miner.exe'
$hash = '3beeea1c6716c9a638dda842983b174d25fe5bd5d5876966150a1297269b95e7'
if ((Get-FileHash -LiteralPath $StagedMiner -Algorithm SHA256).Hash -ne $hash) {
    throw 'Staged Pearl binary does not match the verified release.'
}
$config = Get-Content -Raw -LiteralPath $PrivateConfig | ConvertFrom-Json
if ($config.proxy -ne 'global.pearlfortune.org:443' -or $config.address -cnotmatch '^[A-Za-z0-9]{30,120}$' -or
        $config.worker -cnotmatch '^[A-Za-z0-9_.-]{1,80}$') {
    throw 'Unexpected Pearl configuration.'
}
if (Test-Path -LiteralPath $root) {
    throw 'Seat directory already exists. Use the reviewed upgrade procedure.'
}
$service = New-Object -ComObject 'Schedule.Service'
$service.Connect()
$parent = $service.GetFolder('\')
$null = $parent.CreateFolder('CloudGamingV2', 'D:P(A;OICI;GA;;;SY)(A;OICI;GA;;;BA)(A;OICI;GRGX;;;LS)')
New-Item -ItemType Directory -Path $root | Out-Null
& icacls.exe $root '/inheritance:r' '/grant:r' '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-19:(OI)(CI)RX' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Unable to restrict the seat directory.' }
New-Item -ItemType Directory -Path $minerDir | Out-Null
Copy-Item -LiteralPath $StagedMiner -Destination $target
if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $hash) {
    throw 'Installed Pearl binary hash mismatch.'
}
# Direct invocation without the upstream batch file, which restarts its child.
# The wallet and worker name are never printed.
$arguments = "--proxy $($config.proxy) --address $($config.address) --worker $($config.worker) --gpu-devices 0"
$action = New-ScheduledTaskAction -Execute $target -Argument $arguments -WorkingDirectory $minerDir
$principal = New-ScheduledTaskPrincipal -UserId 'S-1-5-19' -LogonType ServiceAccount -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Disable
Register-ScheduledTask -TaskPath '\CloudGamingV2\' -TaskName 'Pearl-QA' -Action $action -Principal $principal -Settings $settings | Out-Null
if ((Get-ScheduledTask -TaskPath '\CloudGamingV2\' -TaskName 'Pearl-QA').State -ne 'Disabled') {
    throw 'Pearl must be disabled immediately after installation.'
}
Write-Output 'PEARL_STAGED_DISABLED'
