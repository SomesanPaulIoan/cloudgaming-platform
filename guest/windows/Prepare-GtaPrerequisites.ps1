$ErrorActionPreference = 'Stop'
if (![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {
    throw 'GTA prerequisite setup requires the guest provisioning account.'
}

$game = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced'
if (!(Test-Path -LiteralPath $game -PathType Container)) {
    # Developer Full Access attaches the GTA library on its own NVMe port.
    # Assign its drive letter before the prerequisite manifest is inspected.
    # Commercial GTA sessions never carry this developer-only helper.
    $developerLibraries = Join-Path $PSScriptRoot 'Prepare-DeveloperLibraries.ps1'
    if (Test-Path -LiteralPath $developerLibraries -PathType Leaf) {
        $null = & $developerLibraries -SeatUser 'pcg-dev'
    }
}
$vendor = '(?:^|,\s*)(?:CN|O)="?(?:Rockstar Games|Take-Two)'
$products = @{
    'Social-Club-Setup.exe' = @{
        Arguments = '/silent'
        Product = 'Social Club\SocialClubHelper.exe'
    }
    'Rockstar-Games-Launcher.exe' = @{
        # Rockstar added /f as the installer's non-blocking silent path in
        # Launcher 1.0.105. The legacy /t process can remain resident until
        # the service deadline even after the product is installed.
        Arguments = '/s /f'
        Product = 'Launcher\Launcher.exe'
    }
}

# Steam updates the Rockstar SDK content depot independently of the game
# build, which changes the required installer versions and their HasRunKey
# values. Parse installscript_sdk.vdf instead of hardcoding the versions so a
# depot update never leaves Steam stuck in RunningInstallScript.
$vdf = Join-Path $game 'installscript_sdk.vdf'
if (!(Test-Path -LiteralPath $vdf -PathType Leaf)) {
    throw 'The Enhanced Rockstar SDK install script is missing.'
}
$components = @()
foreach ($match in [regex]::Matches((Get-Content -LiteralPath $vdf -Raw),
    '"(?<version>[^"]+)"\s*\{\s*"HasRunKey"\s*"(?<hasRunKey>[^"]+)"\s*"process 1"\s*"(?<process>[^"]+)"\s*"command 1"\s*"(?<command>[^"]+)"')) {
    $installerName = [IO.Path]::GetFileName($match.Groups['process'].Value)
    $product = $products[$installerName]
    if (!$product) { continue }
    $keyName = $match.Groups['hasRunKey'].Value.TrimEnd('\').Split('\')[-1]
    $components += @{
        Installer = $installerName
        Arguments = $product.Arguments
        Product = $product.Product
        Key = $keyName
        Version = $match.Groups['version'].Value
    }
}
if (!$components.Count) {
    throw 'The Enhanced Rockstar SDK install script declared no prerequisites.'
}

function Test-RockstarSignature([string]$Path) {
    $item = Get-Item -LiteralPath $Path -ErrorAction SilentlyContinue
    if (!$item -or $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        return $false
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $item.FullName
    return ($signature.Status -eq 'Valid' -and $signature.SignerCertificate.Subject -match $vendor)
}

# Steam's installscript_sdk.vdf declares these exact installers, arguments
# and completion values for this build. Record completion after setup and verification.
foreach ($component in $components) {
    $product = Join-Path $env:ProgramFiles ('Rockstar Games\' + $component.Product)
    $registry = 'SOFTWARE\Rockstar Games\Steam\' + $component.Key
    $key = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey($registry)
    $completed = if ($key) {
        try { $key.GetValue($component.Version) }
        finally { $key.Dispose() }
    }
    if ($completed -eq 1 -and (Test-RockstarSignature $product)) { continue }

    $installer = Join-Path $game ('Redistributables\' + $component.Installer)
    if (!(Test-RockstarSignature $installer)) {
        throw "Unverified GTA prerequisite installer $($component.Installer)."
    }
    $env:appid = '3240220'
    $process = Start-Process -FilePath $installer -ArgumentList $component.Arguments -PassThru -WindowStyle Hidden
    if (!$process.WaitForExit(90000)) {
        Stop-Process -InputObject $process -Force
        throw "GTA prerequisite setup timed out for $($component.Installer)."
    }
    if ($process.ExitCode -notin @(0, 1638) -or !(Test-RockstarSignature $product)) {
        throw "GTA prerequisite setup failed for $($component.Installer) with $($process.ExitCode)."
    }
    foreach ($view in @([Microsoft.Win32.RegistryView]::Registry64, [Microsoft.Win32.RegistryView]::Registry32)) {
        $machine = [Microsoft.Win32.RegistryKey]::OpenBaseKey([Microsoft.Win32.RegistryHive]::LocalMachine, $view)
        try {
            $key = $machine.CreateSubKey($registry)
            try { $key.SetValue($component.Version, 1, [Microsoft.Win32.RegistryValueKind]::DWord) }
            finally { $key.Dispose() }
        } finally { $machine.Dispose() }
    }
}

# The Rockstar Launcher self-upgrades on its first customer launch, which
# stalls the session's launch window. Pre-run the upgrade once as SYSTEM
# during provisioning so the customer launch starts already current.
$launcherExe = Join-Path $env:ProgramFiles 'Rockstar Games\Launcher\Launcher.exe'
if (Test-RockstarSignature $launcherExe) {
    $env:appid = '3240220'
    $upgrade = Start-Process -FilePath $launcherExe -ArgumentList '-skipPatcherCheck', '-upgrade' -PassThru -WindowStyle Hidden
    if (!$upgrade.WaitForExit(180000)) {
        Stop-Process -InputObject $upgrade -Force
        throw 'Rockstar Launcher upgrade timed out.'
    }
}

$gameKey = 'HKLM:\SOFTWARE\Rockstar Games\GTA V Enhanced'
if (!(Test-Path -LiteralPath $gameKey)) { $null = New-Item -Path $gameKey }
$null = New-ItemProperty -LiteralPath $gameKey -Name InstallFolderSteam -Value ($game + '\') -PropertyType String -Force

$pins = Join-Path $PSScriptRoot 'capture-executables.json'
$manifest = if (Test-Path -LiteralPath $pins -PathType Leaf) {
    Get-Content -LiteralPath $pins -Raw | ConvertFrom-Json
} else {
    [pscustomobject]@{}
}
$helper = Join-Path $env:ProgramFiles 'Rockstar Games\Social Club\SocialClubHelper.exe'
$manifest | Add-Member -NotePropertyName SocialClubHelper -NotePropertyValue @{
    sha256=(Get-FileHash -LiteralPath $helper).Hash
} -Force
$launcher = Join-Path $env:ProgramFiles 'Rockstar Games\Launcher\Launcher.exe'
$manifest | Add-Member -NotePropertyName Launcher -NotePropertyValue @{
    sha256=(Get-FileHash -LiteralPath $launcher).Hash
} -Force
$pending = $pins + '.new'
[IO.File]::WriteAllText($pending, ($manifest | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))
if (Test-Path -LiteralPath $pins -PathType Leaf) {
    [IO.File]::Replace($pending, $pins, [NullString]::Value)
} else {
    [IO.File]::Move($pending, $pins)
}
'GTA_PREREQUISITES_READY'
