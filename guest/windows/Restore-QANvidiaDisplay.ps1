# Restore the emulated maintenance console on QA seat 01.
$ErrorActionPreference = 'Stop'
if (Get-Process GTA5_Enhanced -ErrorAction SilentlyContinue) { throw 'Stop GTA before restoring the maintenance display.' }
$devices = @(Get-PnpDevice -PresentOnly -Class Display | Where-Object InstanceId -like 'PCI\VEN_1234&DEV_1111*')
if ($devices.Count -ne 1) { throw 'Expected exactly one emulated VGA device.' }
if ($devices[0].Status -ne 'OK') { Enable-PnpDevice -InstanceId $devices[0].InstanceId -Confirm:$false }
if ((Get-PnpDevice -InstanceId $devices[0].InstanceId).Status -ne 'OK') {
    throw 'Emulated VGA could not be confirmed. Leaving the NVIDIA display connected.'
}
$task = Get-ScheduledTask -TaskName 'WindowsDisplayQA' -TaskPath '\CloudGamingV2\' -ErrorAction SilentlyContinue
if ($task) {
    if ($task.State -eq 'Running') { Stop-ScheduledTask -InputObject $task }
    Unregister-ScheduledTask -InputObject $task -Confirm:$false
}
'MAINTENANCE_DISPLAY_RESTORED'
