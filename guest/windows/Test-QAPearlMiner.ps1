#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [ValidateRange(30,300)][int]$Seconds = 90,
    [Parameter(Mandatory)][ValidatePattern('^GPU-[0-9a-fA-F-]{36}$')][string]$GpuUuid
)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramData 'CloudGamingV2'
$exe = Join-Path $root 'Pearl\miner.exe'
$hash = '3beeea1c6716c9a638dda842983b174d25fe5bd5d5876966150a1297269b95e7'
$task = Get-ScheduledTask -TaskPath '\CloudGamingV2\' -TaskName 'Pearl-QA'
if ($task.State -ne 'Disabled' -or @($task.Actions).Count -ne 1 -or
        $task.Actions.Execute -ne $exe -or (Get-FileHash -LiteralPath $exe).Hash -ne $hash -or
        (Get-Process -Name miner -ErrorAction SilentlyContinue)) {
    throw 'Require the pinned miner and an idle, disabled Pearl task.'
}
$tool = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
$gpu = @(& $tool '--query-gpu=uuid' '--format=csv,noheader')
if ($LASTEXITCODE -ne 0 -or $gpu.Count -ne 1 -or $gpu[0].Trim() -ne $GpuUuid) {
    throw 'Reviewed GPU not present.'
}
$trace = Join-Path $root ('pearl-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $trace | Out-Null
$stdout = Join-Path $trace 'stdout'
$stderr = Join-Path $trace 'stderr'
$records = [Collections.Generic.List[string]]::new()
$process = $null
$timer = [Diagnostics.Stopwatch]::StartNew()
try {
    $process = Start-Process -FilePath $exe -ArgumentList $task.Actions.Arguments -WorkingDirectory (Split-Path $exe) `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr -WindowStyle Hidden -PassThru
    while (-not $process.WaitForExit(3000) -and $timer.Elapsed.TotalSeconds -lt $Seconds) {
        $record = & $tool '--query-gpu=power.draw,temperature.gpu,memory.used,utilization.gpu' '--format=csv,noheader,nounits'
        if ($LASTEXITCODE -eq 0 -and $record) { $records.Add($record) }
    }
    $minerExit = if ($process.HasExited) { $process.ExitCode } else { $null }
} finally {
    if ($process -and -not $process.HasExited) {
        Stop-Process -InputObject $process -Force
        $process.WaitForExit()
    }
    $lines = @(Get-Content -LiteralPath $stdout,$stderr -ErrorAction SilentlyContinue)
    $rates = @($lines | ForEach-Object {
        if ($_ -match '\bproof_per_sec="?(\d+(?:\.\d+)?)\s+T(?:H)?/s') { [double]$Matches[1] }
    } | Sort-Object)
    $rate = if ($rates.Count) {
        $low = [int][math]::Floor(($rates.Count - 1) / 2)
        $high = [int][math]::Ceiling(($rates.Count - 1) / 2)
        ($rates[$low] + $rates[$high]) / 2
    }
    @{ elapsed_ms = $timer.ElapsedMilliseconds; exit_code = $minerExit; gpu_samples = $records;
       accepted = @($lines -match '\bevent=submit\.ack\b.*\baccepted=true\b').Count;
       rejected = @($lines -match '\bevent=submit\.ack\b.*\baccepted=false\b').Count;
       rates = $rates.Count; median_th_per_sec = $rate;
       has_connect_error = [bool]($lines -match '(failed to connect|connection refused|timed out)');
       has_cuda_error = [bool]($lines -match '(cuda error|cuda.*initializ.*fail|no cuda devices)') } |
        ConvertTo-Json -Depth 3 -Compress
}
