# QA seat 01 only. Launch the persistent monitor before the game.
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
$connect = @'
$ErrorActionPreference = 'Stop'
$control = Join-Path $PSScriptRoot 'DisplayControl.exe'
if ((Get-FileHash -LiteralPath $control).Hash -ne 'C170650A2EE45C9C2BD2CC998CA89A08CB25222C4BB72038B33E2AEB94771801') {
    throw 'The QA display controller failed integrity verification.'
}
$info = [Diagnostics.ProcessStartInfo]::new($control, 'connect')
$info.UseShellExecute = $false
$info.RedirectStandardInput = $true
$info.CreateNoWindow = $true
$child = [Diagnostics.Process]::Start($info)
try {
    $child.WaitForExit()
    throw "The virtual monitor controller exited ($($child.ExitCode))."
} finally {
    if (!$child.HasExited) { $child.Kill() }
}
'@
$connected = $false
$startedDisplay = $false
try {
    $file = Join-Path $root 'ConnectPersistentSeat.ps1'
    $previous = Get-ScheduledTask -TaskName $displayTask -TaskPath $taskPath -ErrorAction SilentlyContinue
    $currentTask = $previous -and $previous.Triggers.CimClass.CimClassName -contains 'MSFT_TaskBootTrigger' -and
        $previous.Actions.Arguments -like '*ConnectPersistentSeat.ps1*'
    if (!$currentTask) {
        if ($previous -and $previous.State -eq 'Running') {
            Stop-ScheduledTask -InputObject $previous
            for ($attempt = 0; $attempt -lt 15; $attempt++) {
                $state = (Get-ScheduledTask -TaskName $displayTask -TaskPath $taskPath).State
                $status = & $control status | Out-String
                if ($state -ne 'Running' -and $status -match 'Monitor: disconnected\.') { break }
                Start-Sleep -Seconds 1
            }
            if ($state -eq 'Running' -or $status -notmatch 'Monitor: disconnected\.') {
                throw 'The old QA display task did not release its monitor.'
            }
        }
        Set-Content -LiteralPath $file -Value $connect
        $action = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument ('-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' + $file + '"')
        $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
            -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1)
        $trigger = New-ScheduledTaskTrigger -AtStartup
        Register-ScheduledTask -TaskName $displayTask -TaskPath $taskPath -Action $action -Trigger $trigger `
            -Settings $settings -User SYSTEM -RunLevel Highest -Force | Out-Null
    }
    $task = Get-ScheduledTask -TaskName $displayTask -TaskPath $taskPath
    if ($task.State -eq 'Running' -and
            (& $control status | Out-String) -match 'Adapter: ready\. Monitor: disconnected\.') {
        # A task launched during boot can stay Running after the driver drops its monitor.
        # Restart only the verified QA task and its connect helper.
        if ($task.Actions.Count -ne 1 -or $task.Actions.Arguments -notlike '*ConnectPersistentSeat.ps1*') {
            throw 'Unexpected QA display task action.'
        }
        Stop-ScheduledTask -InputObject $task
        for ($attempt = 0; $attempt -lt 10; $attempt++) {
            $task = Get-ScheduledTask -TaskName $displayTask -TaskPath $taskPath
            if ($task.State -ne 'Running') { break }
            Start-Sleep -Milliseconds 200
        }
        if ($task.State -eq 'Running') { throw 'The disconnected QA display task did not stop.' }
        $stale = @(Get-CimInstance Win32_Process -Filter "Name = 'DisplayControl.exe'" |
            Where-Object { $_.ExecutablePath -eq $control -and $_.CommandLine -match '\sconnect\s*$' })
        if ($stale.Count -gt 1) { throw 'More than one QA display connect helper remains.' }
        if ($stale.Count -eq 1) { Stop-Process -Id $stale[0].ProcessId }
    }
    if ($task.State -ne 'Running') {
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
    if (Get-ScheduledTask -TaskName $restoreTask -TaskPath $taskPath -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $restoreTask -TaskPath $taskPath -Confirm:$false
    }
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
