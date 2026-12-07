$ErrorActionPreference = 'Stop'
if (![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {
    throw 'GTA prerequisite setup requires the guest provisioning account.'
}

$game = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced'
$vendor = '(?:^|,\s*)(?:CN|O)="?(?:Rockstar Games|Take-Two)'
$components = @(
    @{
        Installer = 'Social-Club-Setup.exe'
        Arguments = '/silent'
        Product = 'Social Club\SocialClubHelper.exe'
        Key = 'SDK'
        Version = '2.4.0.302'
    },
    @{
        Installer = 'Rockstar-Games-Launcher.exe'
        # Rockstar added /f as the installer's non-blocking silent path in
        # Launcher 1.0.105. The legacy /t process can remain resident until
        # the service deadline even after the product is installed.
        Arguments = '/s /f'
        Product = 'Launcher\Launcher.exe'
        Key = 'Launcher'
        Version = '101103150'
    }
)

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

$gameKey = 'HKLM:\SOFTWARE\Rockstar Games\GTA V Enhanced'
if (!(Test-Path -LiteralPath $gameKey)) { $null = New-Item -Path $gameKey }
$null = New-ItemProperty -LiteralPath $gameKey -Name InstallFolderSteam -Value ($game + '\') -PropertyType String -Force

$pins = Join-Path $PSScriptRoot 'capture-executables.json'
$manifest = Get-Content -LiteralPath $pins -Raw | ConvertFrom-Json
$helper = Join-Path $env:ProgramFiles 'Rockstar Games\Social Club\SocialClubHelper.exe'
$manifest | Add-Member -NotePropertyName SocialClubHelper -NotePropertyValue @{
    sha256=(Get-FileHash -LiteralPath $helper).Hash
} -Force
[IO.File]::WriteAllText(($pins + '.new'), ($manifest | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))
[IO.File]::Replace(($pins + '.new'), $pins, [NullString]::Value)
'GTA_PREREQUISITES_READY'
