param([string]$SteamRoot)

$ErrorActionPreference = 'Stop'
if (![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {
    throw 'Steam common redistributable setup requires the guest provisioning account.'
}

$steamRoots = @()
if ($SteamRoot) {
    $root = Get-Item -LiteralPath $SteamRoot -Force
    if (!$root.PSIsContainer -or ($root.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected Steam installation root.'
    }
    $steamRoots += $root.FullName
}
$vcPath = 'SOFTWARE\Valve\Steam\Apps\CommonRedist\vcredist\2019'
$dxPath = 'SOFTWARE\Valve\Steam\Apps\CommonRedist\DirectX\Jun2010'
$vcX86 = 'x86 14.28.29334.0'
$vcX64 = 'x64 14.28.29334.0'

function Test-RunKey {
    param(
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][string]$Value
    )
    foreach ($view in @([Microsoft.Win32.RegistryView]::Registry64,
            [Microsoft.Win32.RegistryView]::Registry32)) {
        $machine = [Microsoft.Win32.RegistryKey]::OpenBaseKey(
            [Microsoft.Win32.RegistryHive]::LocalMachine, $view)
        try {
            $key = $machine.OpenSubKey($Path)
            try {
                if (!$key -or $key.GetValue($Value) -ne 1) { return $false }
            } finally {
                if ($key) { $key.Dispose() }
            }
        } finally {
            $machine.Dispose()
        }
    }
    return $true
}

function Assert-MicrosoftInstaller {
    param([Parameter(Mandatory)][string]$Path)
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unexpected Steam redistributable path $($item.Name)."
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $item.FullName
    if ($signature.Status -ne 'Valid' -or
            $signature.SignerCertificate.Subject -notmatch
            '(?:^|,\s*)(?:CN|O)=\s*"?Microsoft Corporation\b') {
        throw "Unexpected publisher for Steam redistributable $($item.Name)."
    }
}

function Invoke-SilentInstaller {
    param(
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][string[]]$Arguments,
        [Parameter(Mandatory)][int]$TimeoutMs,
        [Parameter(Mandatory)][string]$Name
    )
    $process = Start-Process -FilePath $Path -ArgumentList $Arguments -PassThru -WindowStyle Hidden
    if (!$process.WaitForExit($TimeoutMs)) {
        Stop-Process -InputObject $process -Force
        throw "$Name did not finish installing."
    }
    if ($process.ExitCode -notin @(0, 1638, 3010)) {
        throw "$Name failed to install with exit code $($process.ExitCode)."
    }
}

if ((Test-RunKey $vcPath $vcX86) -and (Test-RunKey $vcPath $vcX64) -and
        (Test-RunKey $dxPath 'dxsetup')) {
    'STEAM_COMMON_REDIST_READY'
    return
}

$systemSteam = Join-Path ${env:ProgramFiles(x86)} 'Steam'
$steamRoots = @($steamRoots + $systemSteam) | Where-Object { $_ } | Select-Object -Unique
if ($steamRoots.Count) {
    $libraryFile = Join-Path $steamRoots[0] 'steamapps\libraryfolders.vdf'
    if (Test-Path -LiteralPath $libraryFile -PathType Leaf) {
        $libraryText = [IO.File]::ReadAllText($libraryFile)
        foreach ($match in [regex]::Matches($libraryText, '"path"\s+"([^"]+)"')) {
            $libraryRoot = $match.Groups[1].Value.Replace('\\', '\')
            if ($libraryRoot -notin $steamRoots -and
                    (Test-Path -LiteralPath (Join-Path $libraryRoot 'steamapps') -PathType Container)) {
                $steamRoots += $libraryRoot
            }
        }
    }
}
$redist = $null
$directXExtract = $null
foreach ($candidate in $steamRoots) {
    $path = Join-Path $candidate 'steamapps\common\Steamworks Shared\_CommonRedist'
    $available = $false
    try {
        $available = Test-Path -LiteralPath $path -PathType Container -ErrorAction Stop
    } catch [System.IO.IOException] {
        # A library VDF can name a drive that has not finished hotplugging yet.
    }
    if ($available) {
        $redist = $path
        break
    }
}
if ($redist) {
    $vcX86Installer = Join-Path $redist 'vcredist\2019\VC_redist.x86.exe'
    $vcX64Installer = Join-Path $redist 'vcredist\2019\VC_redist.x64.exe'
    $directXInstaller = Join-Path $redist 'DirectX\Jun2010\DXSETUP.exe'
    $directXArguments = @('/silent')
} else {
    $bundle = Join-Path $PSScriptRoot 'WindowsRedist'
    $vcX86Installer = Join-Path $bundle 'VC_redist.x86.exe'
    $vcX64Installer = Join-Path $bundle 'VC_redist.x64.exe'
    $directXArchive = Join-Path $bundle 'directx_Jun2010_redist.exe'
    $directXExtract = 'C:\ProgramData\CloudGamingDirectXJun2010'
    Remove-Item -LiteralPath $directXExtract -Recurse -Force -ErrorAction SilentlyContinue
    Assert-MicrosoftInstaller $directXArchive
    Invoke-SilentInstaller $directXArchive @('/Q', "/T:$directXExtract") 180000 'DirectX package extraction'
    $directXFiles = @(Get-ChildItem -LiteralPath $directXExtract -Filter 'DXSETUP.exe' -File -Recurse)
    if ($directXFiles.Count -ne 1) {
        throw 'The signed DirectX package did not extract one setup executable.'
    }
    $directXInstaller = $directXFiles[0].FullName
    $directXArguments = @('/silent')
}
foreach ($installer in @($vcX86Installer, $vcX64Installer, $directXInstaller)) {
    Assert-MicrosoftInstaller $installer
}

# Steam otherwise creates runasadmin.vdf and asks for elevation on every
# Counter-Strike launch when these machine-wide prerequisites are missing.
Invoke-SilentInstaller $vcX86Installer @('/install', '/quiet', '/norestart') 120000 'VC++ 2019 x86'
Invoke-SilentInstaller $vcX64Installer @('/install', '/quiet', '/norestart') 120000 'VC++ 2019 x64'
Invoke-SilentInstaller $directXInstaller $directXArguments 180000 'DirectX Jun2010'
if ($directXExtract) {
    Remove-Item -LiteralPath $directXExtract -Recurse -Force -ErrorAction SilentlyContinue
}

foreach ($view in @([Microsoft.Win32.RegistryView]::Registry64,
        [Microsoft.Win32.RegistryView]::Registry32)) {
    $machine = [Microsoft.Win32.RegistryKey]::OpenBaseKey(
        [Microsoft.Win32.RegistryHive]::LocalMachine, $view)
    try {
        $vc = $machine.CreateSubKey($vcPath)
        try {
            $vc.SetValue($vcX86, 1, [Microsoft.Win32.RegistryValueKind]::DWord)
            $vc.SetValue($vcX64, 1, [Microsoft.Win32.RegistryValueKind]::DWord)
        } finally {
            $vc.Dispose()
        }
        $dx = $machine.CreateSubKey($dxPath)
        try {
            $dx.SetValue('dxsetup', 1, [Microsoft.Win32.RegistryValueKind]::DWord)
        } finally {
            $dx.Dispose()
        }
    } finally {
        $machine.Dispose()
    }
}

if (!(Test-RunKey $vcPath $vcX86) -or !(Test-RunKey $vcPath $vcX64) -or
        !(Test-RunKey $dxPath 'dxsetup')) {
    throw 'Steam common redistributable completion keys were not recorded.'
}
'STEAM_COMMON_REDIST_READY'
