# Invoke from the trusted seat worker after revoking the stream.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Restore','Checkpoint')][string]$Action,
    [Parameter(Mandatory)][string]$ProfilesDirectory,
    [Parameter(Mandatory)][string]$SessionDirectory,
    [Parameter(Mandatory)][uri]$Endpoint,
    [Parameter(Mandatory)][ValidatePattern('^[0-9]{1,15}$')][string]$Build,
    [switch]$AllowActiveCheckpoint,
    [switch]$ClearCommittedLocalSaves
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($ClearCommittedLocalSaves -and ($Action -ne 'Checkpoint' -or $AllowActiveCheckpoint)) {
    throw 'Clearing committed local saves requires a stopped game checkpoint.'
}

if ($Endpoint.AbsoluteUri -cne 'http://10.0.2.2:18752/internal/game-save' -and
    ($Endpoint.Scheme -ne 'https' -or $Endpoint.AbsolutePath -ne '/internal/game-save' -or
        $Endpoint.UserInfo -or $Endpoint.Query -or $Endpoint.Fragment)) {
    throw 'Expected the trusted game save endpoint.'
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
$commitPath = Join-Path $sessionPath 'save-commit.json'
Assert-PlainPath $grantPath
Assert-PlainPath $receiptPath
Assert-PlainPath $commitPath
$grant = [IO.File]::ReadAllText($grantPath).Trim()
if ($grant -cnotmatch '^[A-Za-z0-9_-]{43}$') { throw 'Invalid session save grant.' }
$headers = @{ Authorization = "Bearer $grant" }
if (!$AllowActiveCheckpoint -or $Action -ne 'Checkpoint') { Assert-Stopped }

if ($Action -eq 'Restore') {
    if (Test-Path -LiteralPath $receiptPath) {
        throw 'Restore receipt already exists for this session.'
    }
    if ((Test-Path -LiteralPath $profilesPath) -and !(Test-Path -LiteralPath $profilesPath -PathType Container)) {
        throw 'Expected a GTA Profiles directory.'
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
        if (!(Test-Path -LiteralPath $profilesPath)) {
            [IO.Directory]::Move($stage,$profilesPath)
        } else {
            # The persistent Windows seat may already contain game settings
            # and offline saves. Validate the full merge before adding files.
            foreach ($entry in $entries) {
                $relative = $entry.Name.Replace('/','\')
                $source = Join-Path $stage $relative
                $target = Join-Path $profilesPath $relative
                Assert-PlainPath $target
                if (Test-Path -LiteralPath $target) {
                    if (!(Test-Path -LiteralPath $target -PathType Leaf) -or
                        (Get-FileHash -LiteralPath $source).Hash -ne (Get-FileHash -LiteralPath $target).Hash) {
                        throw 'Local GTA save differs from the Vault save.'
                    }
                }
            }
            foreach ($entry in $entries) {
                $relative = $entry.Name.Replace('/','\')
                $target = Join-Path $profilesPath $relative
                if (!(Test-Path -LiteralPath $target)) {
                    $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
                    [IO.File]::Move((Join-Path $stage $relative),$target)
                }
            }
        }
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

function Complete-LocalSaveCleanup($Commit) {
    Assert-Stopped
    $commitId = ([guid]$Commit.id).ToString()
    $entries = @($Commit.entries)
    if (!$entries.Count -or $entries.Count -gt 96) { throw 'Invalid Vault cleanup receipt.' }
    $confirmed = @()
    foreach ($entry in $entries) {
        if ($entry.relative -cnotmatch '^[a-fA-F0-9]{8}/SGTA5[0-9]{4}(\.bak)?$' -or
                $entry.hash -cnotmatch '^[0-9A-F]{64}$') {
            throw 'Invalid Vault cleanup entry.'
        }
        $local = Join-Path $profilesPath $entry.relative.Replace('/','\')
        Assert-PlainPath $local
        if (Test-Path -LiteralPath $local) {
            if ((Get-FileHash -LiteralPath $local -Algorithm SHA256).Hash -cne $entry.hash) {
                throw 'The verified local save changed after its Vault commit.'
            }
            $confirmed += $local
        }
    }
    foreach ($local in $confirmed) {
        Assert-PlainPath $local
        [IO.File]::Delete($local)
    }
    @{ status = 'COMMITTED'; id = $commitId; count = $entries.Count } | ConvertTo-Json -Compress
}

if ($ClearCommittedLocalSaves -and [IO.File]::Exists($commitPath)) {
    Complete-LocalSaveCleanup (Get-Content -LiteralPath $commitPath -Raw | ConvertFrom-Json)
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
if (!$AllowActiveCheckpoint) { Assert-Stopped }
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
$commitId = ([guid]$committed.id).ToString()
if ($ClearCommittedLocalSaves) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $entries = @(foreach ($relative in $files.Keys) {
            $digest = $sha.ComputeHash([Convert]::FromBase64String($files[$relative]))
            @{ relative = $relative; hash = ([BitConverter]::ToString($digest)).Replace('-','') }
        })
    } finally {
        $sha.Dispose()
    }
    $commit = @{ id = $commitId; entries = $entries }
    Write-NewFile $commitPath ([Text.Encoding]::ASCII.GetBytes(($commit | ConvertTo-Json -Compress -Depth 4)))
    Complete-LocalSaveCleanup $commit
    return
}
@{ status = 'COMMITTED'; id = $commitId; count = $files.Count } | ConvertTo-Json -Compress
