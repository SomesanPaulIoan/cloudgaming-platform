#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Quiesce','Resume')][string]$Action,
    [Parameter(Mandatory)][ValidatePattern('^GPU-[0-9a-fA-F-]{36}$')][string]$GpuUuid,
    [Parameter(Mandatory)][ValidateRange(64,4096)][int]$IdleMemoryMaxMiB,
    [Parameter(Mandatory)][Guid]$Session,
    [Parameter(Mandatory)][ValidateRange(0,2147483647)][int]$Revision
)
$ErrorActionPreference = 'Stop'
$timer = [Diagnostics.Stopwatch]::StartNew()
$root = Join-Path $env:ProgramData 'CloudGamingV2'
$exe = Join-Path $root 'Pearl\miner.exe'
$statePath = Join-Path $root 'pearl-seat-fence.json'
$taskPath = '\CloudGamingV2\'
$taskName = 'Pearl-QA'
$driverTool = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
$hash = '3beeea1c6716c9a638dda842983b174d25fe5bd5d5876966150a1297269b95e7'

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
    $task = Get-ScheduledTask -TaskPath $taskPath -TaskName $taskName
    if (@($task.Actions).Count -ne 1 -or $task.Actions.Execute -ne $exe -or
            @($task.Triggers | Where-Object { $_ }).Count -ne 0 -or $task.Settings.RestartCount) {
        throw 'Pearl must have exactly one controller-owned, on-demand task.'
    }
    $fence = if (Test-Path -LiteralPath $statePath) { Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json }
    if (($fence -and $Revision -lt $fence.revision) -or
            ($fence -and $Revision -eq $fence.revision -and
              ($Session.ToString() -ne $fence.session -or $Action -ne $fence.action))) {
        throw 'Stale or conflicting seat command.'
    }
    function Get-OwnedMiner {
        $matches = @(Get-CimInstance Win32_Process -Filter "Name='miner.exe'")
        if ($matches | Where-Object { $_.ExecutablePath -ne $exe }) {
            throw 'Another miner process is present or its owner cannot be verified.'
        }
        $matches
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
        Disable-ScheduledTask -TaskPath $taskPath -TaskName $taskName | Out-Null
        if ($task.State -eq 'Running') {
            Stop-ScheduledTask -TaskPath $taskPath -TaskName $taskName
        }
        $consecutiveIdle = 0
        for ($i = 0; $i -lt 25; $i++) {
            $remaining = @(Get-OwnedMiner)
            $gpu = Read-PearlGpu
            $disabled = (Get-ScheduledTask -TaskPath $taskPath -TaskName $taskName).State -eq 'Disabled'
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
        Enable-ScheduledTask -TaskPath $taskPath -TaskName $taskName | Out-Null
        Start-ScheduledTask -TaskPath $taskPath -TaskName $taskName
    }
    for ($i = 0; $i -lt 15; $i++) {
        if (@(Get-OwnedMiner).Count -eq 1) {
            @{ outcome = 'MINER_PROCESS_OBSERVED'; revision = $Revision;
               elapsed_ms = $timer.ElapsedMilliseconds } | ConvertTo-Json -Compress
            return
        }
        Start-Sleep -Seconds 1
    }
    throw 'Miner process did not start.'
} finally {
    if ($locked) { $lock.ReleaseMutex() }
    $lock.Dispose()
}
