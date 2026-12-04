param(
    [ValidateRange(1024, 65535)][int]$Port = 32123,
    [Parameter(Mandatory)][string]$StatusFile,
    [Parameter(Mandatory)][string]$StopFile
)
$ErrorActionPreference = 'Stop'
$listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
try {
    [IO.File]::WriteAllText($StatusFile, 'menu', [Text.Encoding]::ASCII)
    $listener.Start()
    while (!(Test-Path -LiteralPath $StopFile -PathType Leaf)) {
        if (!$listener.Pending()) {
            Start-Sleep -Milliseconds 25
            continue
        }
        $client = $listener.AcceptTcpClient()
        try {
            $stream = $client.GetStream()
            $reader = [IO.StreamReader]::new(
                $stream, [Text.Encoding]::ASCII, $false, 1024, $true)
            $length = 0
            while (($line = $reader.ReadLine()) -ne $null -and $line.Length -gt 0) {
                if ($line -match '^Content-Length:\s*([0-9]{1,7})\s*$') {
                    $length = [int]$Matches[1]
                }
            }
            if ($length -gt 0 -and $length -le 1048576) {
                $characters = [char[]]::new($length)
                $read = 0
                while ($read -lt $length) {
                    $count = $reader.Read($characters, $read, $length - $read)
                    if ($count -le 0) { break }
                    $read += $count
                }
                $body = if ($read -gt 0) { -join $characters[0..($read - 1)] } else { '' }
                $state = 'menu'
                try {
                    $payload = $body | ConvertFrom-Json
                    if ($payload.map -and
                            ![string]::IsNullOrWhiteSpace([string]$payload.map.name)) {
                        $state = 'game'
                    }
                } catch {
                    # A malformed or partial state leaves the last safe mode.
                    $state = (Get-Content -LiteralPath $StatusFile -Raw -ErrorAction SilentlyContinue).Trim()
                    if ($state -notin @('menu', 'game')) { $state = 'menu' }
                }
                [IO.File]::WriteAllText($StatusFile, $state, [Text.Encoding]::ASCII)
            }
            $response = [Text.Encoding]::ASCII.GetBytes(
                "HTTP/1.1 200 OK`r`nContent-Length: 0`r`nConnection: close`r`n`r`n")
            $stream.Write($response, 0, $response.Length)
            $stream.Flush()
            $reader.Dispose()
        } finally {
            $client.Dispose()
        }
    }
} finally {
    $listener.Stop()
    Remove-Item -LiteralPath $StatusFile, $StopFile -Force -ErrorAction SilentlyContinue
}
