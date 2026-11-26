param(
    [Parameter(Mandatory)]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[A-Za-z0-9_-]{32}/whip$')]
    [string]$Endpoint,
    [switch]$PilotStun
)
$ErrorActionPreference = 'Stop'
$inputScript = Join-Path $PSScriptRoot 'Run-QAPilotInput.ps1'
$inputEndpoint = $Endpoint.Substring(0, $Endpoint.LastIndexOf('/')) + '/control'
$receiver = Start-Process "$PSHOME\powershell.exe" -ArgumentList @(
    '-NoProfile','-NonInteractive','-WindowStyle','Hidden','-ExecutionPolicy','RemoteSigned',
    '-File', ('"' + $inputScript + '"'), '-Endpoint', $inputEndpoint
) -PassThru
try {
    & (Join-Path $PSScriptRoot 'Test-QAWebRtc.ps1') -Endpoint $Endpoint -GtaEnhanced -DurationSeconds 600 -PilotStun:$PilotStun -PilotLowDelay
    exit $LASTEXITCODE
} finally {
    # Allow the input client to observe revocation and release held keys.
    if (!$receiver.WaitForExit(1500)) {
        Stop-Process -InputObject $receiver -ErrorAction SilentlyContinue
    }
}
