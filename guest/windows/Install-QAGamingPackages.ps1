#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PackageDirectory,
    [Parameter(Mandatory)][string]$ManifestPath,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$ManifestSha256,
    [string[]]$Include
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $PackageDirectory).Path
if ((Get-FileHash -LiteralPath $ManifestPath -Algorithm SHA256).Hash -ne $ManifestSha256) {
    throw 'Package manifest checksum mismatch.'
}
$manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
$seen = @{}
if ($Include) {
    foreach ($name in $Include) {
        if ($manifest.packages.file -notcontains $name) { throw 'Unknown package in requested subset.' }
    }
}
$verified = foreach ($package in $manifest.packages) {
    if ($Include -and $Include -notcontains $package.file) { continue }
    if ($package.file -notmatch '^[\w.-]+\.(msi|exe)$' -or $seen.ContainsKey($package.file)) {
        throw 'Invalid or duplicate package name.'
    }
    $seen[$package.file] = $true
    $file = Get-Item -LiteralPath (Join-Path $root $package.file)
    if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint -or
            (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ne $package.sha256) {
        throw 'Package checksum mismatch.'
    }
    # The exact GStreamer release is unsigned; its hash was checked against
    # the upstream .sha256sum over TLS. Every other package uses Authenticode.
    $publishedGStreamer = $package.file -eq 'gstreamer-1.0-msvc-x86_64-1.28.9.exe' -and
        $package.sha256 -eq 'ce4008705e8c6fe92803535b82fb3d6551e183f438e6ef26682ac4d0aca61076'
    if (-not $publishedGStreamer) {
        $signature = Get-AuthenticodeSignature -LiteralPath $file.FullName
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $package.signer) {
            throw 'Package signature is not approved.'
        }
    }
    [pscustomobject]@{ Path = $file.FullName; Args = [string[]]$package.arguments }
}
if (-not $verified) { throw 'No approved packages.' }
foreach ($item in $verified) {
    if ($item.Path.EndsWith('.msi', [StringComparison]::OrdinalIgnoreCase)) {
        $process = Start-Process -FilePath "$env:SystemRoot\System32\msiexec.exe" -ArgumentList (@('/i', ('"{0}"' -f $item.Path), '/qn', '/norestart') + $item.Args) -Wait -PassThru
    } elseif ($item.Args) {
        $process = Start-Process -FilePath $item.Path -ArgumentList $item.Args -Wait -PassThru
    } else {
        $process = Start-Process -FilePath $item.Path -Wait -PassThru
    }
    if ($process.ExitCode -notin @(0, 3010)) { throw "Installer exit code $($process.ExitCode)." }
    if ($process.ExitCode -eq 3010) { exit 3010 }
}
