# Inventory only. Steam's own file verification and entitlement remain separate.
$ErrorActionPreference = 'Stop'
$volumes = @(Get-Volume -FileSystemLabel 'PCG-WIN-GAMES' -ErrorAction SilentlyContinue)
$volume = if ($volumes.Count -eq 1 -and $volumes[0].FileSystem -eq 'NTFS' -and $volumes[0].DriveLetter) { $volumes[0] }
$apps = @{
    3240220 = @{ Build = '25971420'; Exe = 'GTA5_Enhanced.exe' }
    271590 = @{ Build = '24129523'; Exe = 'GTA5.exe' }
}
$games = foreach ($app in ($apps.Keys | Sort-Object)) {
    $game = $apps[$app]
    $record = [ordered]@{app_id=$app;expected_build=$game.Build;payload_state='VOLUME_PENDING';steam_verified=$false}
    if ($volume) {
        $steamapps = Join-Path ($volume.DriveLetter + ':\') 'SteamLibrary\steamapps'
        $manifest = Join-Path $steamapps "appmanifest_$app.acf"
        $record.payload_state = 'MANIFEST_PENDING'
        if (Test-Path -LiteralPath $manifest -PathType Leaf) {
            $file = Get-Item -LiteralPath $manifest
            if ($file.Length -gt 1048576 -or $file.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw 'Unexpected Steam manifest file.'
            }
            $text = Get-Content -Raw -LiteralPath $manifest
            $directory = [regex]::Match($text, '(?m)^\s*"installdir"\s+"([A-Za-z0-9 _.-]{1,128})"\s*$')
            if ($text -notmatch ('(?m)^\s*"appid"\s+"' + $app + '"\s*$') -or
                $text -notmatch ('(?m)^\s*"buildid"\s+"' + $game.Build + '"\s*$') -or
                -not $directory.Success -or $directory.Groups[1].Value -in @('.', '..')) {
                $record.payload_state = 'MANIFEST_MISMATCH'
            } else {
                $exe = Join-Path (Join-Path (Join-Path $steamapps 'common') $directory.Groups[1].Value) $game.Exe
                $record.payload_state = if (Test-Path -LiteralPath $exe -PathType Leaf) {'PAYLOAD_PRESENT'} else {'EXECUTABLE_PENDING'}
            }
        }
    }
    [pscustomobject]$record
}
@{mounted=[bool]$volume;games=@($games)} | ConvertTo-Json -Depth 4 -Compress
