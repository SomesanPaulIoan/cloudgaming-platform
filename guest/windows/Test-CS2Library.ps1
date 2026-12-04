param(
    [Parameter(Mandatory)][ValidatePattern('^[A-Z]:\\SteamLibrary$')][string]$Library,
    [Parameter(Mandatory)][ValidatePattern('^[0-9]{1,15}$')][string]$Build,
    [Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$ExecutableSha256,
    [switch]$RestoreManifest
)

$ErrorActionPreference = 'Stop'
$directory = 'Counter-Strike Global Offensive'
$manifest = Join-Path $Library 'steamapps\appmanifest_730.acf'
$executable = Join-Path $Library "steamapps\common\$directory\game\bin\win64\cs2.exe"
$manifestPresent = Test-Path -LiteralPath $manifest

function Assert-PlainLibraryPath([string]$Path) {
    for ($cursor = $Path; $cursor; $cursor = [IO.Path]::GetDirectoryName($cursor)) {
        if ((Get-Item -LiteralPath $cursor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'cs2-check-library-link'
        }
    }
}

function Read-CS2Manifest([string]$Path) {
    $text = Get-Content -LiteralPath $Path -Raw
    $values = @{}
    foreach ($key in @('appid', 'StateFlags', 'buildid', 'installdir', 'SizeOnDisk', 'BytesToDownload', 'BytesDownloaded')) {
        $matches = [regex]::Matches($text, ('(?im)^\s*"' + $key + '"\s+"([^"]+)"\s*$'))
        if ($matches.Count -eq 1) { $values[$key] = $matches[0].Groups[1].Value }
    }
    if ($values.appid -cne '730' -or $values.buildid -cne $Build -or $values.installdir -cne $directory) {
        throw 'cs2-check-manifest-identity'
    }
    return $values
}

function Test-CompleteCS2Manifest($Fields) {
    return $Fields.StateFlags -ceq '4' -and
        $Fields.SizeOnDisk -match '^[1-9][0-9]{0,14}$' -and
        $Fields.BytesDownloaded -match '^[0-9]+$' -and $Fields.BytesDownloaded -ceq $Fields.BytesToDownload
}

Assert-PlainLibraryPath $executable
Assert-PlainLibraryPath (Split-Path -Parent $manifest)
if (!(Test-Path -LiteralPath $executable -PathType Leaf)) { throw 'cs2-check-executable-type' }
if ($manifestPresent) {
    Assert-PlainLibraryPath $manifest
    if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) { throw 'cs2-check-manifest-type' }
    $fields = Read-CS2Manifest $manifest
}
$digest = (Get-FileHash -LiteralPath $executable -Algorithm SHA256).Hash
if ($digest -ne $ExecutableSha256) { throw 'cs2-check-executable-hash' }
$signature = Get-AuthenticodeSignature -LiteralPath $executable
if ($signature.Status -ne 'Valid' -or
    $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {
    throw 'cs2-check-valve-signature'
}

if (!$manifestPresent -or !(Test-CompleteCS2Manifest $fields)) {
    if (!$RestoreManifest -or $Build -ne '27045800') { throw 'cs2-check-manifest-state' }
    $seed = Join-Path $PSScriptRoot 'cs2-27045800.acf'
    if ((Get-FileHash -LiteralPath $seed -Algorithm SHA256).Hash -ne
        'bedbcdeb1ca8aab9b9fdfdb4c9ef25108cdbe03e9411ff0afe4f3627c55f9be6') {
        throw 'cs2-check-seed-hash'
    }
    $fields = Read-CS2Manifest $seed
    if (!(Test-CompleteCS2Manifest $fields)) { throw 'cs2-check-seed-state' }
    $next = $manifest + '.pcg-' + [Guid]::NewGuid().ToString('N')
    try {
        [IO.File]::Copy($seed, $next, $false)
        if ($manifestPresent) { [IO.File]::Replace($next, $manifest, [NullString]::Value) }
        else { [IO.File]::Move($next, $manifest) }
    } finally {
        if ([IO.File]::Exists($next)) { [IO.File]::Delete($next) }
    }
}
[ordered]@{
    outcome = 'CS2_LIBRARY_VERIFIED'
    app_id = 730
    build = $Build
    bytes = [long]$fields.SizeOnDisk
    executable_sha256 = $digest.ToLowerInvariant()
} | ConvertTo-Json -Compress
