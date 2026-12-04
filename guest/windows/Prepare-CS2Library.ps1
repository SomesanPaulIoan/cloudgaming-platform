param(
    [Parameter(Mandatory)][ValidatePattern('^[0-9]{1,15}$')][string]$Build,
    [Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$ExecutableSha256,
    [ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$OverlaySeat,
    [switch]$StopSteamOnly
)

$ErrorActionPreference = 'Stop'
$stage = 'steam-shutdown'
$diagnostic = Join-Path $env:ProgramFiles 'CloudGaming\Customer\cs2-library-status.txt'
$timings = [ordered]@{}
$timer = [Diagnostics.Stopwatch]::StartNew()
function Mark-Stage([string]$Name) {
    $timings[$Name] = [Math]::Round($timer.Elapsed.TotalSeconds, 2)
}
trap {
    if ($_.Exception.Message -cmatch '^cs2-check-([a-z-]+)$') { $stage = 'check-' + $Matches[1] }
    $failure = 'CS2_LIBRARY_ERROR stage=' + $stage + ' type=' + $_.Exception.GetType().Name
    $detail = ($_.Exception.Message -replace '[\r\n]+', ' ').Trim()
    if ($detail.Length -gt 500) { $detail = $detail.Substring(0, 500) }
    $timingText = $timings | ConvertTo-Json -Compress
    Set-Content -LiteralPath $diagnostic -Value ($failure + "`n" + $detail + "`nTIMINGS=" + $timingText) -Encoding Ascii -ErrorAction SilentlyContinue
    $failure
    exit 0
}
if ($OverlaySeat) {
    $principal = Get-LocalUser -Name $OverlaySeat
    . (Join-Path $PSScriptRoot 'Get-CustomerSteamRoot.ps1')
    $expectedSteam = Join-Path (Get-CustomerSteamRoot) 'steam.exe'
    $runKey = [Microsoft.Win32.Registry]::Users.OpenSubKey(
        ($principal.SID.Value + '\Software\Microsoft\Windows\CurrentVersion\Run'), $true)
    if ($runKey) {
        try {
            $autoStart = $runKey.GetValue('Steam')
            if ($autoStart -and $autoStart -match ('^"?'+[regex]::Escape($expectedSteam)+'"?(?:\s|$)')) {
                $runKey.DeleteValue('Steam', $false)
            }
        } finally { $runKey.Dispose() }
    }
}
if (Get-Process steam -ErrorAction SilentlyContinue) {
    if (!$OverlaySeat) { throw 'Steam must be stopped before registering the CS2 library.' }
    $stage = 'steam-shutdown-signature'
    . (Join-Path $PSScriptRoot 'Get-CustomerSteamRoot.ps1')
    $runningSteam = Get-Item -LiteralPath (Join-Path (Get-CustomerSteamRoot) 'steam.exe')
    $publisher = Get-AuthenticodeSignature -LiteralPath $runningSteam.FullName
    if (($runningSteam.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        $publisher.Status -ne 'Valid' -or
        $publisher.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {
        throw 'Expected a Valve-signed Steam client before shutting it down.'
    }
    $principal = Get-LocalUser -Name $OverlaySeat
    $stage = 'steam-shutdown-request'
    Add-Type -Path (Join-Path $PSScriptRoot 'CustomerConsole.cs')
    [CustomerConsole]::Run($principal.SID.Value, $runningSteam.FullName, '-shutdown', 0) | Out-Null
    for ($wait = 0; $wait -lt 15 -and (Get-Process steam -ErrorAction SilentlyContinue); $wait++) {
        Start-Sleep -Seconds 1
    }
    $stage = 'steam-shutdown-process'
    foreach ($process in Get-CimInstance Win32_Process -Filter "Name='steam.exe'") {
        if ($process.SessionId -eq 0 -or $process.ExecutablePath -ne $runningSteam.FullName -or
            (Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid).Sid -ne $principal.SID.Value) {
            throw 'Unexpected Steam process during library registration.'
        }
        $target = Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue
        if (!$target) { continue }
        if ($target.StartTime.ToUniversalTime().Ticks -ne $process.CreationDate.ToUniversalTime().Ticks) {
            # WMI timestamps have microsecond precision, unlike GetProcessTimes.
            if ([Math]::Abs($target.StartTime.ToUniversalTime().Ticks - $process.CreationDate.ToUniversalTime().Ticks) -gt 9) {
                throw 'Steam process changed during shutdown.'
            }
        }
        try { Stop-Process -InputObject $target -Force -ErrorAction Stop }
        catch { if (!$target.HasExited) { throw } }
        if (!$target.WaitForExit(3000)) { throw 'Steam did not exit before library registration.' }
    }
}
Mark-Stage 'steam-shutdown'
if ($StopSteamOnly -and !$OverlaySeat) {
    throw 'A deferred CS2 library requires the limited Windows seat.'
}
. (Join-Path $PSScriptRoot 'Get-CustomerSteamRoot.ps1')
$steam = Get-CustomerSteamRoot
$stage = 'steam-common-redist'
$redistMarker = Join-Path $PSScriptRoot 'steam-common-redist.ready'
if (!(Test-Path -LiteralPath $redistMarker -PathType Leaf)) {
    $redist = & (Join-Path $PSScriptRoot 'Prepare-SteamCommonRedist.ps1') -SteamRoot $steam
    if ($redist -cne 'STEAM_COMMON_REDIST_READY') {
        throw 'Steam common redistributable preparation did not complete.'
    }
    Set-Content -LiteralPath $redistMarker -Value 'STEAM_COMMON_REDIST_READY' -Encoding Ascii
}
Mark-Stage 'steam-common-redist'
if ($StopSteamOnly) {
    'CS2_STEAM_STOPPED'
    return
}
$stage = 'disk-discovery'
$parts = @()
for ($attempt=0; $attempt -lt 30; $attempt++) {
    if ($attempt -in 0, 5, 10, 15, 20, 25) { Update-HostStorageCache -ErrorAction SilentlyContinue }
    $disks = @(Get-Disk | Where-Object {
        !$_.IsBoot -and !$_.IsSystem -and $_.BusType -eq 'USB' -and
            "$($_.Model)".Trim() -eq 'QEMU HARDDISK'
    })
    $parts = @()
    foreach ($disk in $disks) {
        $stage = 'volume-discovery'
        if ($disk.IsOffline) { Set-Disk -InputObject $disk -IsOffline $false }
        $matching = @(Get-Partition -DiskNumber $disk.Number -ErrorAction SilentlyContinue | Where-Object {
            !$_.IsBoot -and !$_.IsSystem -and @(Get-Volume -Partition $_ -ErrorAction SilentlyContinue |
                Where-Object { $_.FileSystemLabel -eq 'CS2-Library' -and $_.FileSystem -eq 'NTFS' }).Count -eq 1
        })
        if ($matching.Count -gt 1) { throw 'Ambiguous CS2 library volume.' }
        if ($matching.Count -eq 1) { $parts += $matching }
    }
    if ($parts.Count -gt 1) { throw 'Ambiguous CS2 library disk.' }
    if ($parts.Count -eq 1) { break }
    Start-Sleep -Seconds 1
}
if ($parts.Count -ne 1) { throw 'Expected the dedicated CS2 library volume.' }
Mark-Stage 'disk-discovery'
$stage = 'drive-letter'
$partition = $parts[0]
if ($partition.DriveLetter -ne 'G') {
    if (Get-Volume -DriveLetter G -ErrorAction SilentlyContinue) { throw 'The game drive letter is already occupied.' }
    Set-Partition -InputObject $partition -NewDriveLetter G
}
Mark-Stage 'drive-letter'
$stage = 'build-verification'
$library = 'G:\SteamLibrary'
$manifest = Join-Path $library 'steamapps\appmanifest_730.acf'
$exe = Join-Path $library 'steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe'
for ($attempt=0; $attempt -lt 8; $attempt++) {
    if ((Test-Path -LiteralPath $exe -PathType Leaf) -and (Test-Path -LiteralPath $manifest -PathType Leaf)) { break }
    Start-Sleep -Seconds 1
}
if (!(Test-Path -LiteralPath $exe -PathType Leaf)) {
    $stage = 'missing-executable'
    throw 'The CS2 executable is missing from the registered library.'
}
$stage = 'build-verification'
$verified = & (Join-Path $PSScriptRoot 'Test-CS2Library.ps1') -Library $library -Build $Build -ExecutableSha256 $ExecutableSha256 -RestoreManifest:([bool]$OverlaySeat) |
    ConvertFrom-Json
if ($verified.outcome -ne 'CS2_LIBRARY_VERIFIED') { throw 'The CS2 build verification did not complete.' }
Mark-Stage 'build-verification'
if ($OverlaySeat) {
    $stage = 'overlay-permissions'
    $seat = Get-LocalUser -Name $OverlaySeat
    $permission = '*' + $seat.SID.Value + ':(OI)(CI)M'
    & icacls.exe $library /grant $permission /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not grant the seat write access to its CS2 overlay.' }
}
Mark-Stage 'overlay-permissions'

$stage = 'steam-signature'
$pins = @{}
$approvedSteam = @{
    steam = 'steam.exe'
    steamwebhelper = 'bin\cef\cef.win64\steamwebhelper.exe'
}
foreach ($name in $approvedSteam.Keys) {
    $path = Join-Path $steam $approvedSteam[$name]
    $pins[$name] = @{sha256 = ''; titles = @('Sign in to Steam', 'Steam Sign In', 'Steam Login', 'Steam Guard')}
    # A clean Steam installation downloads WebHelper on first start. Capture
    # stays closed until the observer verifies its publisher and pins its hash.
    if ($name -eq 'steamwebhelper' -and !(Test-Path -LiteralPath $path -PathType Leaf)) { continue }
    if ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Unexpected link in the Steam installation.'
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $path
    if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {
        throw 'The installed Steam executable did not pass Valve signature verification.'
    }
    $pins[$name].sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
}
$pins.cs2 = @{sha256 = $verified.executable_sha256}
$steamApps = Join-Path $steam 'steamapps'
$null = [IO.Directory]::CreateDirectory($steamApps)
$mainPath = $steam.Replace('\','\\')
$gamePath = $library.Replace('\','\\')
$folders = @"
"libraryfolders"
{
    "0"
    {
        "path" "$mainPath"
        "apps" {}
    }
    "1"
    {
        "path" "$gamePath"
        "apps"
        {
            "730" "$($verified.bytes)"
        }
    }
}
"@
function Write-CS2Metadata($Path, $Contents) {
    $temporary = $Path + '.pcg-' + [Guid]::NewGuid().ToString('N')
    try {
        [IO.File]::WriteAllText($temporary, $Contents, [Text.UTF8Encoding]::new($false))
        if ([IO.File]::Exists($Path)) { [IO.File]::Replace($temporary, $Path, [NullString]::Value) }
        else { [IO.File]::Move($temporary, $Path) }
    } finally {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }
}
$stage = 'steam-library-registration'
Write-CS2Metadata (Join-Path $steamApps 'libraryfolders.vdf') $folders
$stage = 'gsi-config'
$gsiSource = Join-Path $PSScriptRoot 'gamestate_integration_cloudgaming.cfg'
$gsiDirectory = Join-Path $library 'steamapps\common\Counter-Strike Global Offensive\game\csgo\cfg'
$null = [IO.Directory]::CreateDirectory($gsiDirectory)
Write-CS2Metadata (Join-Path $gsiDirectory 'gamestate_integration_cloudgaming.cfg') (
    [IO.File]::ReadAllText($gsiSource, [Text.Encoding]::UTF8))
Mark-Stage 'gsi-config'
$stage = 'capture-manifest'
$captureManifest = Join-Path $PSScriptRoot 'capture-executables.json'
$current = if ([IO.File]::Exists($captureManifest)) {
    Get-Content -LiteralPath $captureManifest -Raw | ConvertFrom-Json
} else { [pscustomobject]@{} }
foreach ($name in $pins.Keys) {
    $prior = $current.PSObject.Properties[$name]
    if ($prior -and $pins[$name].ContainsKey('titles')) {
        $pins[$name].titles = @(@($prior.Value.titles) + $pins[$name].titles |
            Where-Object { $_ -is [string] } | Select-Object -Unique)
    }
    $current | Add-Member -NotePropertyName $name -NotePropertyValue $pins[$name] -Force
}
Write-CS2Metadata $captureManifest ($current | ConvertTo-Json -Depth 5)
Mark-Stage 'metadata'
$timingText = $timings | ConvertTo-Json -Compress
Set-Content -LiteralPath $diagnostic -Value ('CS2_LIBRARY_READY' + "`nTIMINGS=" + $timingText) -Encoding Ascii -ErrorAction SilentlyContinue
'CS2_LIBRARY_READY'
