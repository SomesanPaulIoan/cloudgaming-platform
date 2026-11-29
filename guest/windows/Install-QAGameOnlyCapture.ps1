#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PluginPath,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$ExpectedSha256
)
$ErrorActionPreference = 'Stop'
$stockHash = '178489dbccb3e9dcc92db20875176dca1df71892a9b1787ab4342f0465250b96'
$source = Get-Item -LiteralPath $PluginPath
if ($source.PSIsContainer -or ($source.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    $ExpectedSha256 -eq $stockHash -or
    (Get-FileHash -LiteralPath $source.FullName -Algorithm SHA256).Hash -ne $ExpectedSha256) {
    throw 'The capture plugin must match the reviewed patched artifact.'
}
$programFiles = [Environment]::GetFolderPath('ProgramFiles')
$destination = Join-Path $programFiles 'CloudGaming Game-Only Capture'
if (Test-Path -LiteralPath $destination) {
    throw 'A capture plugin is already installed. Update it only while all Game-Only sessions are stopped.'
}
$staging = Join-Path $programFiles ('CloudGaming Game-Only Staging ' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $staging
try {
    $plugin = Join-Path $staging 'gstd3d11.dll'
    Copy-Item -LiteralPath $source.FullName -Destination $plugin
    if ((Get-FileHash -LiteralPath $plugin -Algorithm SHA256).Hash -ne $ExpectedSha256) {
        throw 'The staged capture plugin differs from the reviewed artifact.'
    }
    Set-Content -LiteralPath (Join-Path $staging 'gstd3d11.sha256') -Value $ExpectedSha256 -Encoding Ascii
    [IO.Directory]::Move($staging, $destination)
} finally {
    if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
}
