#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Quiesce','Resume','CheckShare')][string]$Action,
    [Parameter(Mandatory)][ValidatePattern('^GPU-[0-9a-fA-F-]{36}$')][string]$GpuUuid,
    [Parameter(Mandatory)][ValidateRange(64,4096)][int]$IdleMemoryMaxMiB,
    [Parameter(Mandatory)][Guid]$Session,
    [Parameter(Mandatory)][ValidateRange(0,2147483647)][int]$Revision,
    [ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$IdleUser
)
$ErrorActionPreference = 'Stop'
$timer = [Diagnostics.Stopwatch]::StartNew()
$root = Join-Path $env:ProgramData 'CloudGamingV2'
$exe = Join-Path $root 'Pearl\miner.exe'
$statePath = Join-Path $root 'pearl-seat-fence.json'
$taskPath = '\CloudGamingV2\'
$taskName = 'Pearl-QA'
$driverTool = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
$hash = 'cb28b6da97fc762aa62c54ea876217e136dcd2f3278157a6ebf02f4dc7ecf086'

# The provisioning operator must make this directory writable only by SYSTEM
# and Administrators. The gaming account never owns or inherits write access.
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Administrative controller required.'
}
$lock = [Threading.Mutex]::new($false, 'Global\CloudGamingV2-PearlSeat')
$locked = $false
try {
    $locked = $lock.WaitOne(0)
    if (-not $locked) { throw 'Another seat command is active.' }
    $file = Get-Item -LiteralPath $exe
    if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint -or
            (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $hash) {
        throw 'Unapproved Pearl executable.'
    }
    $idle = if ($IdleUser) { Get-LocalUser -Name $IdleUser }
    if ($idle) {
        if (!('CustomerConsole' -as [type])) {
            Add-Type -Path 'C:\Program Files\CloudGaming\Customer\CustomerConsole.cs'
        }
        if (![CustomerConsole]::IsOwnedBy($idle.SID.Value)) {
            throw 'The verified idle account must own the console.'
        }
        $runner = 'C:\Program Files\CloudGaming\Idle\Start-WarmPearl.ps1'
        $shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' +
            $runner + '" -Session ' + $Session + ' -Revision ' + $Revision
    } else {
        $task = Get-ScheduledTask -TaskPath $taskPath -TaskName $taskName
        if (@($task.Actions).Count -ne 1 -or $task.Actions.Execute -ne $exe -or
                @($task.Triggers | Where-Object { $_ }).Count -ne 0 -or $task.Settings.RestartCount) {
            throw 'Pearl must have exactly one controller-owned, on-demand task.'
        }
    }
    $fence = if (Test-Path -LiteralPath $statePath) { Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json }
    $runDirectory = Join-Path $root ("PearlRuns\{0}.{1}" -f $Session,$Revision)
    $log = Join-Path $runDirectory 'miner.log'
    if ($Action -eq 'CheckShare') {
        if (!$idle -or !$fence -or $fence.revision -ne $Revision -or
                $fence.session -cne $Session.ToString() -or $fence.action -ne 'Resume') {
            throw 'Expected the active interactive mining attempt.'
        }
    }
    if (($fence -and $Revision -lt $fence.revision) -or
            ($fence -and $Revision -eq $fence.revision -and
              ($Session.ToString() -ne $fence.session -or ($Action -ne $fence.action -and $Action -ne 'CheckShare')))) {
        throw 'Stale or conflicting seat command.'
    }
    function Get-OwnedMiner {
        $matches = @(Get-CimInstance Win32_Process -Filter "Name='miner.exe'")
        if ($matches | Where-Object { $_.ExecutablePath -ne $exe }) {
            throw 'Another miner process is present or its owner cannot be verified.'
        }
        if ($idle) {
            foreach ($process in $matches) {
                $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
                if (!$process.SessionId -or $owner.ReturnValue -ne 0 -or $owner.Sid -ne $idle.SID.Value) {
                    throw 'Pearl does not belong to the interactive idle account.'
                }
            }
        }
        $matches
    }
    if ($Action -eq 'CheckShare') {
        $logs = @(@($log, (Join-Path $runDirectory 'miner.stderr')) |
            Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
        $running = @(Get-OwnedMiner).Count -eq 1
        $acceptedMarker = Join-Path $runDirectory 'share-accepted'
        $accepted = $running -and (Test-Path -LiteralPath $acceptedMarker -PathType Leaf)
        if ($running -and !$accepted) {
            # The miner can append quickly enough that scanning the whole file
            # blocks QGA. Inspect only a bounded tail for a recent ACK, then
            # cache the positive result for this immutable run identity.
            foreach ($candidate in $logs) {
                $tail = @(Get-Content -LiteralPath $candidate -Tail 512 -ErrorAction SilentlyContinue)
                if ($tail -match 'event=submit[.]ack .*accepted=true(?:\s|$)') {
                    [IO.File]::WriteAllText($acceptedMarker, 'accepted')
                    $accepted = $true
                    break
                }
            }
        }
        $reason = $null
        if (!$running) {
            $status = Join-Path $runDirectory 'exit.txt'
            $exitCode = Get-Content -LiteralPath $status -TotalCount 1 -ErrorAction SilentlyContinue
            $tail = if ($logs.Count) { @(Get-Content -LiteralPath $logs -Tail 30 -ErrorAction SilentlyContinue) }
            $reason = if ($tail -match 'dns|resolve|tls|tcp|connection refused|handshake') { 'pool_connection' }
                elseif ($tail -match 'cuda|device|nvml|out of memory') { 'gpu_initialization' }
                elseif ($exitCode -match '^(native:-?\d{1,12}|wrapper:[A-Za-z]{1,60})$') { $exitCode }
                else { 'unknown' }
        }
        @{ outcome = $(if ($accepted) { 'MINER_SHARE_ACCEPTED' }
            elseif (!$running) { 'MINER_STOPPED' } else { 'MINER_SHARE_PENDING' });
           revision = $Revision; reason = $reason } | ConvertTo-Json -Compress
        return
    }
    function Read-PearlGpu {
        $rows = @(& $driverTool '--query-gpu=uuid,memory.used,utilization.gpu' '--format=csv,noheader,nounits')
        if ($LASTEXITCODE -ne 0 -or $rows.Count -ne 1 -or
                $rows[0] -notmatch '^(GPU-[0-9A-Fa-f-]+),\s*(\d+),\s*(\d+)$' -or $Matches[1] -ne $GpuUuid) {
            throw 'The reviewed dedicated GPU is unavailable.'
        }
        [pscustomobject]@{ MemoryMiB = [int]$Matches[2]; BusyPercent = [int]$Matches[3] }
    }
    # Persist the fence before the external change: same command can be retried,
    # while an older controller can never restart the miner.
    $temp = Join-Path $root ('pearl-fence-' + [Guid]::NewGuid().ToString() + '.new')
    @{ revision = $Revision; action = $Action; session = $Session.ToString() } |
        ConvertTo-Json -Compress | Set-Content -LiteralPath $temp -Encoding UTF8
    if (Test-Path -LiteralPath $statePath) {
        [IO.File]::Replace($temp, $statePath, [NullString]::Value)
    } else {
        [IO.File]::Move($temp, $statePath)
    }
    if ($Action -eq 'Quiesce') {
        if ($idle) {
            $wrappers = @(Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" | Where-Object {
                $_.ExecutablePath -eq $shell -and $_.SessionId -ne 0 -and
                $_.CommandLine -match [regex]::Escape('-File "' + $runner + '" -Session ')
            })
            foreach ($wrapper in $wrappers) {
                $owner = Invoke-CimMethod -InputObject $wrapper -MethodName GetOwnerSid
                if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne $idle.SID.Value) {
                    throw 'Unexpected owner of the idle miner launcher.'
                }
                Stop-Process -Id $wrapper.ProcessId -Force -ErrorAction SilentlyContinue
            }
        } else {
            Disable-ScheduledTask -TaskPath $taskPath -TaskName $taskName | Out-Null
            if ($task.State -in @('Running','Queued')) {
                Stop-ScheduledTask -TaskPath $taskPath -TaskName $taskName
            }
        }
        $consecutiveIdle = 0
        for ($i = 0; $i -lt 25; $i++) {
            $remaining = @(Get-OwnedMiner)
            $gpu = Read-PearlGpu
            if ($idle) {
                foreach ($process in $remaining) {
                    Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
                }
            }
            $disabled = $idle -or (Get-ScheduledTask -TaskPath $taskPath -TaskName $taskName).State -eq 'Disabled'
            if ($remaining.Count -eq 0 -and $disabled -and $gpu.MemoryMiB -le $IdleMemoryMaxMiB -and $gpu.BusyPercent -le 5) {
                $consecutiveIdle++
                if ($consecutiveIdle -eq 3) {
                    @{ outcome = 'GPU_QUIESCED'; revision = $Revision; memory_mib = $gpu.MemoryMiB;
                       elapsed_ms = $timer.ElapsedMilliseconds } | ConvertTo-Json -Compress
                    return
                }
            } else {
                $consecutiveIdle = 0
            }
            Start-Sleep -Seconds 1
        }
        throw 'Miner task stayed disabled. GPU quiescence was not confirmed.'
    }
    # Resume is only dispatched by the controller after revoking streaming and
    # proving save checkpoint and private-profile cleanup. This result records
    # process start only; the controller must verify a fresh accepted share.
    $null = Read-PearlGpu
    $miners = @(Get-OwnedMiner)
    if ($miners.Count -gt 1) { throw 'Duplicate miners detected.' }
    if ($miners.Count -eq 0) {
        if ($idle) {
            $defender = Get-MpComputerStatus
            if (!$defender.RealTimeProtectionEnabled -or !$defender.AntivirusEnabled) {
                throw 'Microsoft Defender must be active in the warm Windows guest.'
            }
            if (Test-Path -LiteralPath $runDirectory) {
                # The controller retries the same immutable fence after a lost
                # receipt. If the prior launch exited before presenting a
                # process, retain its diagnostics and retry under the same
                # revision with a fresh immutable log directory.
                $archive = $runDirectory + '.attempt-' +
                    [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')
                Move-Item -LiteralPath $runDirectory -Destination $archive
            }
            New-Item -ItemType Directory -Path $runDirectory | Out-Null
            & icacls.exe $runDirectory '/grant' ('*'+$idle.SID.Value+':(OI)(CI)M') | Out-Null
            if ($LASTEXITCODE) { throw 'Unable to allow mining output to the dedicated log.' }
            $launcherId = [CustomerConsole]::Run($idle.SID.Value,$shell,$arguments,0)
            if ($launcherId -le 0) { throw 'The idle miner launcher returned no process ID.' }
            [IO.File]::WriteAllText(
                (Join-Path $runDirectory 'launcher.pid'),
                [string]$launcherId,
                [Text.UTF8Encoding]::new($false))
        } else {
            Enable-ScheduledTask -TaskPath $taskPath -TaskName $taskName | Out-Null
            Start-ScheduledTask -TaskPath $taskPath -TaskName $taskName
        }
    }
    # A profile-switch reboot can make the first interactive launch wait on
    # Defender, the shell, and network initialization before the GPU appears.
    for ($i = 0; $i -lt 180; $i++) {
        if (@(Get-OwnedMiner).Count -eq 1) {
            @{ outcome = 'MINER_PROCESS_OBSERVED'; revision = $Revision;
               elapsed_ms = $timer.ElapsedMilliseconds } | ConvertTo-Json -Compress
            return
        }
        if ($idle -and $launcherId -and !(Get-Process -Id $launcherId -ErrorAction SilentlyContinue)) {
            break
        }
        Start-Sleep -Seconds 1
    }
    if (Test-Path -LiteralPath $runDirectory) {
        $exitPath = Join-Path $runDirectory 'exit.txt'
        $stderrPath = Join-Path $runDirectory 'miner.stderr'
        $stdoutPath = Join-Path $runDirectory 'miner.log'
        $exit = if (Test-Path -LiteralPath $exitPath -PathType Leaf) {
            ((Get-Content -LiteralPath $exitPath -TotalCount 1 -ErrorAction SilentlyContinue) -join ' ').Trim()
        } else { 'not-written' }
        $stderr = if (Test-Path -LiteralPath $stderrPath -PathType Leaf) {
            ((Get-Content -LiteralPath $stderrPath -Tail 12 -ErrorAction SilentlyContinue) -join ' ').Trim()
        } else { '' }
        $stdout = if (Test-Path -LiteralPath $stdoutPath -PathType Leaf) {
            ((Get-Content -LiteralPath $stdoutPath -Tail 12 -ErrorAction SilentlyContinue) -join ' ').Trim()
        } else { '' }
        $detail = "exit=$exit stderr=$stderr stdout=$stdout"
        if ($detail.Length -gt 1600) { $detail = $detail.Substring($detail.Length - 1600) }
        throw "The interactive Pearl process did not start. $detail"
    }
    if ($idle) { throw 'The interactive Pearl process did not start.' }
    $lastResult = (Get-ScheduledTaskInfo -TaskPath $taskPath -TaskName $taskName).LastTaskResult
    throw ('Miner process did not start. Scheduled task result 0x{0:X8}.' -f $lastResult)
} finally {
    if ($locked) { $lock.ReleaseMutex() }
    $lock.Dispose()
}
