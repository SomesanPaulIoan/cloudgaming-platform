# Records GTA's DXGI Present calls through ETW without loading code into the game.
param([ValidateRange(5,30)][int]$Seconds = 12)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
$expected = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
$game = @(Get-Process GTA5_Enhanced -ErrorAction Stop | Where-Object {
    [QAGameImage]::Path($_.Id) -eq $expected -and $_.SessionId -ne 0
})
if ($game.Count -ne 1) { throw 'The verified GTA process is unavailable.' }

$session = 'CloudGamingGtaPresents-' + [Guid]::NewGuid().ToString('N')
$path = Join-Path $env:TEMP ($session + '.etl')
try {
    $start = & logman.exe start $session -p 'Microsoft-Windows-DXGI' 0x2 0x5 -o $path -max 12 -ets
    if ($LASTEXITCODE -ne 0) { throw ($start | Out-String) }
    try { Start-Sleep -Seconds $Seconds }
    finally {
        $stop = & logman.exe stop $session -ets
        if ($LASTEXITCODE -ne 0) { throw ($stop | Out-String) }
    }
    # Present_Start (42) and PresentMultiplaneOverlay_Start (55) each identify the swap chain.
    $rows = @(Get-WinEvent -FilterHashtable @{Path=$path;Id=42,55} -Oldest -ErrorAction SilentlyContinue |
        Where-Object { $_.ProcessId -eq $game[0].Id -and $_.Properties.Count -gt 0 })
    if (!$rows.Count) { throw 'No DXGI Present_Start events were observed for the GTA process.' }
    $results = foreach ($chain in ($rows | Group-Object { $_.Properties[0].Value })) {
        $events = @($chain.Group | Sort-Object TimeCreated)
        if ($events.Count -lt 2) { continue }
        $intervals = @(for ($i=1; $i -lt $events.Count; $i++) {
            ($events[$i].TimeCreated - $events[$i-1].TimeCreated).TotalMilliseconds
        })
        $sorted = @($intervals | Sort-Object)
        $duration = ($events[-1].TimeCreated - $events[0].TimeCreated).TotalSeconds
        if ($duration -gt 0) {
            @{presents=$events.Count;fps=[Math]::Round(($events.Count-1)/$duration,2);
              p99_ms=$sorted[[int][Math]::Floor(($sorted.Count-1)*.99)]}
        }
    }
    @{metric='DXGI application Present submission';swapchains=@($results)} | ConvertTo-Json -Compress
} finally {
    Remove-Item -LiteralPath $path -ErrorAction SilentlyContinue
}
