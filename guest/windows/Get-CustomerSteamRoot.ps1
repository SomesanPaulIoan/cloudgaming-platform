function Get-CustomerSteamRoot {
    $assets = 'C:\Program Files\CloudGaming\Customer'
    $mode = Join-Path $assets 'portable-steam'
    if (!(Test-Path -LiteralPath $mode)) {
        return (Join-Path ${env:ProgramFiles(x86)} 'Steam')
    }
    $marker = Get-Item -LiteralPath $mode -Force
    if ($marker.PSIsContainer -or ($marker.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            (Get-Content -LiteralPath $mode -Raw).Trim() -cne 'portable') {
        throw 'Unexpected portable Steam mode marker'
    }
    $root = 'P:\Profile\Steam'
    foreach ($directory in @('P:\Profile', $root)) {
        $item = Get-Item -LiteralPath $directory -Force
        if (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Unexpected portable Steam directory'
        }
    }
    return $root
}
