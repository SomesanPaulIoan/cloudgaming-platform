# QA seat 01 only. Keep the emulated VGA available for timed recovery.
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramData 'CloudGamingV2\vds-qa'
$control = Join-Path $root 'DisplayControl.exe'
$approvedHash = 'C170650A2EE45C9C2BD2CC998CA89A08CB25222C4BB72038B33E2AEB94771801'
$taskPath = '\CloudGamingV2\'
if (!(Test-Path -LiteralPath $control -PathType Leaf)) { throw 'The installed QA virtual display controller is missing.' }
if ((Get-Item -LiteralPath $root).Attributes -band [IO.FileAttributes]::ReparsePoint -or
        (Get-Item -LiteralPath $control).Attributes -band [IO.FileAttributes]::ReparsePoint -or
        (Get-FileHash -LiteralPath $control).Hash -ne $approvedHash) {
    throw 'The QA virtual display controller did not pass integrity verification.'
}
if (Get-Process GTA5_Enhanced -ErrorAction SilentlyContinue) { throw 'Stop GTA before preparing the display.' }

$displayTask = 'WindowsDisplayQA'
$restoreTask = 'RestoreEmulatedVgaQA'
$vga = @(Get-PnpDevice -PresentOnly -Class Display | Where-Object InstanceId -like 'PCI\VEN_1234&DEV_1111*')
if ($vga.Count -ne 1) { throw 'Expected exactly one emulated VGA device.' }
$id = $vga[0].InstanceId
$restore = "Enable-PnpDevice -InstanceId '$id' -Confirm:`$false"
$restoreAction = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument ('-NoProfile -NonInteractive -Command "'+$restore+'"')

$connect = @'
$ErrorActionPreference = 'Stop'
$info = [Diagnostics.ProcessStartInfo]::new((Join-Path $PSScriptRoot 'DisplayControl.exe'), 'connect')
$info.UseShellExecute = $false
$info.RedirectStandardInput = $true
$info.CreateNoWindow = $true
$child = [Diagnostics.Process]::Start($info)
try {
    if (!$child.WaitForExit(1440000)) {
        $child.StandardInput.WriteLine()
        $child.WaitForExit(5000) | Out-Null
    }
} finally {
    if (!$child.HasExited) { $child.Kill() }
}
'@
$connected = $false
$startedDisplay = $false
try {
    # Renew our monitor when preparing a new game. A monitor can still report
    # connected shortly before the previous QA task reaches its time limit.
    $previous = Get-ScheduledTask -TaskName $displayTask -TaskPath $taskPath -ErrorAction SilentlyContinue
    if ($previous -and $previous.State -eq 'Running') {
        Stop-ScheduledTask -InputObject $previous
        for ($attempt = 0; $attempt -lt 15; $attempt++) {
            $state = (Get-ScheduledTask -TaskName $displayTask -TaskPath $taskPath).State
            $current = & $control status | Out-String
            if ($state -ne 'Running' -and $current -match 'Monitor: disconnected\.') { break }
            Start-Sleep -Seconds 1
        }
        if ($state -eq 'Running' -or $current -notmatch 'Monitor: disconnected\.') {
            throw 'The previous QA display task did not release its monitor.'
        }
    }
    $current = & $control status | Out-String
    if ($current -notmatch 'Monitor: connected\.') {
        $file = Join-Path $root 'ConnectSeat.ps1'
        Set-Content -LiteralPath $file -Value $connect
        $action = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument ('-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' + $file + '"')
        $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::FromMinutes(25)) -MultipleInstances IgnoreNew
        Register-ScheduledTask -TaskName $displayTask -TaskPath $taskPath -Action $action -Settings $settings -User SYSTEM -RunLevel Highest -Force | Out-Null
        Start-ScheduledTask -TaskName $displayTask -TaskPath $taskPath
        $startedDisplay = $true
    }
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        $current = & $control status | Out-String
        $mode = Get-CimInstance Win32_VideoController | Where-Object {
            $_.Name -eq 'Titan Virtual Display Studio' -and $_.CurrentHorizontalResolution -eq 1920 -and
            $_.CurrentVerticalResolution -eq 1080 -and $_.CurrentRefreshRate -eq 60
        }
        if ($current -match 'Monitor: connected\.' -and $mode) { $connected = $true; break }
        Start-Sleep -Seconds 1
    }
    if (!$connected) { throw 'NVIDIA virtual monitor did not reach 1080p60.' }
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(18)
    Register-ScheduledTask -TaskName $restoreTask -TaskPath $taskPath -Action $restoreAction -Trigger $trigger -User SYSTEM -RunLevel Highest -Force | Out-Null
    if ($vga[0].Status -eq 'OK') { Disable-PnpDevice -InstanceId $id -Confirm:$false }
    if ((Get-PnpDevice -InstanceId $id).Status -eq 'OK') { throw 'Emulated VGA remains enabled.' }
    'DISPLAY_PREPARED'
} catch {
    Enable-PnpDevice -InstanceId $id -Confirm:$false -ErrorAction SilentlyContinue
    if ($startedDisplay) {
        Stop-ScheduledTask -TaskName $displayTask -TaskPath $taskPath -ErrorAction SilentlyContinue
    }
    throw
}
