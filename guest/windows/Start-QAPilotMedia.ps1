param(
    [Parameter(Mandatory)]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[A-Za-z0-9_-]{32}/whip$')]
    [string]$Endpoint,
    [switch]$PilotStun,
    [switch]$PilotLan,
    [switch]$PilotDirectSender,
    [switch]$PilotDirectAudio,
    [switch]$PilotGcc1ms,
    [switch]$PilotDxgi,
    [switch]$PilotGameOnly,
    [switch]$PilotTrace,
    [switch]$PilotVideoOnly,
    [ValidateSet(0,5000,8000,12000,15000)][int]$PilotVideoKbps = 0,
    [switch]$PilotGccFollow,
    [ValidateSet(-1,0,10,20)][int]$PilotFecPercent = -1,
    [ValidateSet(10,20)][int]$PilotAudioFrameMs = 20,
    [ValidateSet(0,20,30)][int]$PilotPlayoutMaxMs = 0,
    [switch]$PilotSeparateAudioSync,
    [switch]$PilotOpus10ms,
    [switch]$PilotWhipVideoUnsynced,
    [switch]$PilotDataChannel
)
$ErrorActionPreference = 'Stop'
if ($PilotGameOnly -and (!$PilotDataChannel -or $PilotDxgi)) {
    throw 'Game-only requires window capture and DataChannel input.'
}
$inputScript = Join-Path $PSScriptRoot 'Run-QAPilotInput.ps1'
$inputEndpoint = $Endpoint.Substring(0, $Endpoint.LastIndexOf('/')) + '/control'
$receiver = if (!$PilotDataChannel) {
    Start-Process "$PSHOME\powershell.exe" -ArgumentList @(
        '-NoProfile','-NonInteractive','-WindowStyle','Hidden','-ExecutionPolicy','RemoteSigned',
        '-File', ('"' + $inputScript + '"'), '-Endpoint', $inputEndpoint
    ) -PassThru
}
try {
    if ($PilotDataChannel) {
        if ($PilotTrace) {
            foreach ($receipt in @('cloudgaming-gta-pipeline-timing.log', 'cloudgaming-qa-input-timing.json',
                                   'cloudgaming-gta-probe.failure', 'cloudgaming-gta-launcher.failure')) {
                $path = Join-Path $env:TEMP $receipt
                if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
            }
        }
        $lease = $Endpoint.Substring(0, $Endpoint.LastIndexOf('/')) + '/lease'
        $reachable = $false
        $leaseStatus = 'no response'
        for ($attempt = 0; $attempt -lt 5; $attempt++) {
            $request = [Net.WebRequest]::Create($lease)
            $request.Proxy = $null
            $request.AllowAutoRedirect = $false
            $request.Timeout = 500
            try {
                $response = $request.GetResponse()
                try { $reachable = $response.StatusCode -eq [Net.HttpStatusCode]::NoContent }
                finally { $response.Dispose() }
                if ($reachable) { break }
            } catch [Net.WebException] {
                $leaseStatus = [string]$_.Exception.Status
                if ($_.Exception.Response) {
                    $leaseStatus = 'HTTP ' + [int]$_.Exception.Response.StatusCode
                    $_.Exception.Response.Dispose()
                    break
                }
            }
            Start-Sleep -Milliseconds 250
        }
        if (!$reachable) { throw "The local media lease endpoint is unavailable ($leaseStatus)." }
        $env:NO_PROXY = (@($env:NO_PROXY, '10.0.2.2') | Where-Object { $_ }) -join ','
    }
    $duration = if ($PilotTrace) { 750 } else { 600 }
    & (Join-Path $PSScriptRoot 'Test-QAWebRtc.ps1') -Endpoint $Endpoint -GtaEnhanced -DurationSeconds $duration -PilotStun:$PilotStun -PilotLan:$PilotLan -PilotDirectSender:$PilotDirectSender -PilotDirectAudio:$PilotDirectAudio -PilotGcc1ms:$PilotGcc1ms -PilotLowDelay -PilotDataChannel:$PilotDataChannel -PilotDxgi:$PilotDxgi -PilotGameOnly:$PilotGameOnly -PilotTrace:$PilotTrace -PilotVideoOnly:$PilotVideoOnly -PilotVideoKbps $PilotVideoKbps -PilotGccFollow:$PilotGccFollow -PilotFecPercent $PilotFecPercent -PilotAudioFrameMs $PilotAudioFrameMs -PilotPlayoutMaxMs $PilotPlayoutMaxMs -PilotSeparateAudioSync:$PilotSeparateAudioSync -PilotOpus10ms:$PilotOpus10ms -PilotWhipVideoUnsynced:$PilotWhipVideoUnsynced
    exit $LASTEXITCODE
} catch {
    if ($PilotTrace) {
        ($_.Exception.Message -replace '/[A-Za-z0-9_-]{32}/','/[probe]/') |
            Set-Content -LiteralPath (Join-Path $env:TEMP 'cloudgaming-gta-launcher.failure')
    }
    throw
} finally {
    # Allow the input client to observe revocation and release held keys.
    if ($receiver -and !$receiver.WaitForExit(1500)) {
        Stop-Process -InputObject $receiver -ErrorAction SilentlyContinue
    }
}
