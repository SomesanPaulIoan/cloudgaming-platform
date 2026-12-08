[CmdletBinding()]
param(
    [ValidateSet(1920, 2560)][int]$Width = 2560,
    [ValidateSet(1080, 1440)][int]$Height = 1440,
    [ValidateRange(10, 120)][int]$DurationSeconds = 30,
    [string]$SeatUser = 'pcg-idle',
    [ValidateSet('wgc-window', 'wgc-monitor', 'dxgi-monitor', 'gdi-monitor', 'dx9-monitor')]
    [string[]]$Modes = @('wgc-window')
)
$ErrorActionPreference = 'Stop'
if ($SeatUser -notmatch '^pcg-[a-z0-9]{1,16}$') {
    throw 'Expected a limited QA seat name.'
}
$root = 'C:\ProgramData\CloudGamingPatternQA'
$console = Join-Path $root 'CustomerConsole.cs'
$runner = Join-Path $root 'Measure-QANativeCapture.ps1'
$status = Join-Path $root 'native-capture\runner-status.json'
foreach ($path in @($console, $runner)) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Missing native capture runner asset: $path"
    }
}
$null = [IO.Directory]::CreateDirectory((Split-Path -Parent $status))
Add-Type -Path $console
$user = Get-LocalUser -Name $SeatUser -ErrorAction Stop
if (!$user.Enabled) {
    throw 'The limited QA seat is disabled.'
}
$arguments = (
    '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned ' +
    "-File `"$runner`" -Width $Width -Height $Height -DurationSeconds $DurationSeconds " +
    "-Modes $(@($Modes | ForEach-Object { $_ }) -join ',')"
)
$started = [DateTime]::UtcNow
try {
    $exitCode = [CustomerConsole]::Run(
        $user.SID.Value,
        'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe',
        $arguments,
        ($DurationSeconds + 90) * 1000)
} catch {
    $record = [ordered]@{
        started_at = $started.ToString('o')
        finished_at = [DateTime]::UtcNow.ToString('o')
        width = $Width
        height = $Height
        error = $_.Exception.Message
    }
    $record | ConvertTo-Json -Compress | Set-Content -LiteralPath $status -Encoding UTF8
    throw
}
[ordered]@{
    started_at = $started.ToString('o')
    finished_at = [DateTime]::UtcNow.ToString('o')
    width = $Width
    height = $Height
    exit_code = $exitCode
} | ConvertTo-Json -Compress | Set-Content -LiteralPath $status -Encoding UTF8
if ($exitCode -ne 0) {
    throw "The native capture runner exited with code $exitCode."
}
