# Invoke from the trusted seat worker after the game has stopped.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Restore','Checkpoint')][string]$Action,
    [Parameter(Mandatory)][string]$ProfilesDirectory,
    [Parameter(Mandatory)][string]$SessionDirectory,
    [Parameter(Mandatory)][uri]$Endpoint,
    [Parameter(Mandatory)][ValidatePattern('^[0-9]{1,15}$')][string]$Build
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

if ($Endpoint.Scheme -ne 'https' -or $Endpoint.AbsolutePath -ne '/internal/game-save' -or
        $Endpoint.UserInfo -or $Endpoint.Query -or $Endpoint.Fragment) {
    throw 'Expected the trusted HTTPS game save endpoint.'
}

function Assert-PlainPath([string]$Path) {
    $cursor = [IO.Path]::GetFullPath($Path)
    while ($cursor) {
        if ([IO.File]::Exists($cursor) -or [IO.Directory]::Exists($cursor)) {
            if (([IO.File]::GetAttributes($cursor) -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw 'Reparse points are forbidden in save paths.'
            }
        }
        $cursor = [IO.Path]::GetDirectoryName($cursor)
    }
}

function Assert-Stopped {
    if (Get-Process -Name GTA5_Enhanced -ErrorAction SilentlyContinue) {
        throw 'Stop GTA before restoring or checkpointing saves.'
    }
}

function Write-NewFile([string]$Path, [byte[]]$Bytes) {
    $file = [IO.File]::Open($Path,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try {
        $file.Write($Bytes,0,$Bytes.Length)
        $file.Flush($true)
    } finally {
        $file.Dispose()
    }
}

$profilesPath = [IO.Path]::GetFullPath($ProfilesDirectory).TrimEnd('\')
$sessionPath = [IO.Path]::GetFullPath($SessionDirectory).TrimEnd('\')
if ($profilesPath -notmatch '^[A-Za-z]:\\' -or $sessionPath -notmatch '^[A-Za-z]:\\' -or
        [IO.Path]::GetFileName($profilesPath) -ne 'Profiles' -or
        $sessionPath -eq $profilesPath -or
        $sessionPath.StartsWith($profilesPath + '\',[StringComparison]::OrdinalIgnoreCase)) {
    throw 'Expected separate GTA Profiles and session directories.'
}
Assert-PlainPath $profilesPath
Assert-PlainPath $sessionPath
$grantPath = Join-Path $sessionPath 'save-grant.txt'
$receiptPath = Join-Path $sessionPath 'save-parent.txt'
Assert-PlainPath $grantPath
Assert-PlainPath $receiptPath
$grant = [IO.File]::ReadAllText($grantPath).Trim()
if ($grant -cnotmatch '^[A-Za-z0-9_-]{43}$') { throw 'Invalid session save grant.' }
$headers = @{ Authorization = "Bearer $grant" }
Assert-Stopped

if ($Action -eq 'Restore') {
    if ((Test-Path -LiteralPath $profilesPath) -or (Test-Path -LiteralPath $receiptPath)) {
        throw 'Restore requires a fresh session profile.'
    }
    $head = Invoke-RestMethod -Uri $Endpoint -Method Get -Headers $headers -TimeoutSec 30 -MaximumRedirection 0
    if (!$head.PSObject.Properties['id'] -or !$head.PSObject.Properties['files'] -or
            $head.files -isnot [pscustomobject]) {
        throw 'Invalid save manifest.'
    }
    $headId = if ($null -eq $head.id) { '' } else { ([guid]$head.id).ToString() }
    $entries = @($head.files.PSObject.Properties)
    if ($entries.Count -gt 96 -or ($headId -and !$entries.Count)) { throw 'Invalid save manifest.' }
    $stage = Join-Path ([IO.Path]::GetDirectoryName($profilesPath)) ('.pcg-restore-' + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $stage | Out-Null
    try {
        $total = 0
        foreach ($entry in $entries) {
            if ($entry.Name -cnotmatch '^[a-fA-F0-9]{8}/SGTA5[0-9]{4}(\.bak)?$' -or
                    $entry.Value -isnot [string] -or $entry.Value.Length -gt 3MB) {
                throw 'Invalid save manifest entry.'
            }
            $bytes = [Convert]::FromBase64String($entry.Value)
            $total += $bytes.Length
            if (!$bytes.Length -or $bytes.Length -gt 2MB -or $total -gt 24MB) {
                throw 'Save manifest exceeds its size limits.'
            }
            $target = Join-Path $stage $entry.Name.Replace('/','\')
            [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
            Write-NewFile $target $bytes
        }
        Assert-Stopped
        [IO.Directory]::Move($stage,$profilesPath)
        # A failure after the rename leaves the slot fenced. Checkpoint requires this receipt.
        Write-NewFile $receiptPath ([Text.Encoding]::ASCII.GetBytes($headId + "`n"))
    } finally {
        if ([IO.Directory]::Exists($stage)) {
            Remove-Item -LiteralPath $stage -Recurse -Force
        }
    }
    @{ status = 'RESTORED'; count = $entries.Count } | ConvertTo-Json -Compress
    return
}

$parent = [IO.File]::ReadAllText($receiptPath).Trim()
if ($parent) { $parent = ([guid]$parent).ToString() }
$files = @{}
$total = 0
foreach ($profile in (Get-ChildItem -LiteralPath $profilesPath -Directory -ErrorAction Stop)) {
    if ($profile.Name -cnotmatch '^[a-fA-F0-9]{8}$') { continue }
    Assert-PlainPath $profile.FullName
    foreach ($save in (Get-ChildItem -LiteralPath $profile.FullName -File -ErrorAction Stop)) {
        if ($save.Name -cnotmatch '^SGTA5[0-9]{4}(\.bak)?$') { continue }
        Assert-PlainPath $save.FullName
        $stream = [IO.File]::Open($save.FullName,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::None)
        try {
            if (!$stream.Length -or $stream.Length -gt 2MB -or $files.Count -ge 96) {
                throw 'Invalid save file size or count.'
            }
            $total += $stream.Length
            if ($total -gt 24MB) { throw 'Save batch exceeds its size limit.' }
            $buffer = [byte[]]::new([int]$stream.Length)
            $offset = 0
            while ($offset -lt $buffer.Length) {
                $read = $stream.Read($buffer,$offset,$buffer.Length - $offset)
                if (!$read) { throw 'Incomplete save read.' }
                $offset += $read
            }
            $files[$profile.Name + '/' + $save.Name] = [Convert]::ToBase64String($buffer)
        } finally {
            $stream.Dispose()
        }
    }
}
Assert-Stopped
if (!$files.Count) {
    if ($parent) { throw 'Previously restored saves are missing. Keep the slot fenced.' }
    @{ status = 'NO_LOCAL_SAVE' } | ConvertTo-Json -Compress
    return
}
$request = @{
    build = $Build
    parent = if ($parent) { $parent } else { $null }
    files = $files
} | ConvertTo-Json -Compress
$committed = Invoke-RestMethod -Uri $Endpoint -Method Post -Headers $headers -ContentType 'application/json' `
    -Body $request -TimeoutSec 60 -MaximumRedirection 0
if ($committed.status -cne 'COMMITTED') { throw 'Save conflict. Keep the slot fenced for reconciliation.' }
@{ status = 'COMMITTED'; id = ([guid]$committed.id).ToString(); count = $files.Count } | ConvertTo-Json -Compress
