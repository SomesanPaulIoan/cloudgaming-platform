# Runs only in the dedicated idle account's interactive console.
param([Parameter(Mandatory)][Guid]$Session,
      [Parameter(Mandatory)][ValidateRange(1,2147483647)][int]$Revision)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramData 'CloudGamingV2'
$exe = Join-Path $root 'Pearl\miner.exe'
$config = Get-Content -Raw -LiteralPath (Join-Path $root 'pearl-private.json') | ConvertFrom-Json
$log = Join-Path $root ("PearlRuns\{0}.{1}\miner.log" -f $Session,$Revision)
$errlog = Join-Path (Split-Path -Parent $log) 'miner.stderr'
$status = Join-Path (Split-Path -Parent $log) 'exit.txt'
try {
    $minerArguments = @('--proxy', $config.proxy, '--address', $config.address, '--worker', $config.worker,
        '--gpu-devices', '0')
    $process = Start-Process -FilePath $exe -ArgumentList $minerArguments -WorkingDirectory (Split-Path -Parent $exe) `
        -NoNewWindow -RedirectStandardOutput $log -RedirectStandardError $errlog -PassThru -Wait
    $code = $process.ExitCode
    Set-Content -LiteralPath $status -Value ("native:{0}" -f $code) -Encoding Ascii
    exit $code
} catch {
    Set-Content -LiteralPath $status -Value ("wrapper:{0}" -f $_.Exception.GetType().Name) -Encoding Ascii
    exit 1
}
