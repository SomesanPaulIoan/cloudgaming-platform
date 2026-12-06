param([string]$SteamRoot)

$ErrorActionPreference = 'Stop'
if (![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {
    throw 'Steam common redistributable setup requires the guest provisioning account.'
}

$vc2010Path = 'SOFTWARE\Valve\Steam\Apps\CommonRedist\vcredist\2010'
$vc2022Path = 'SOFTWARE\Valve\Steam\Apps\CommonRedist\vcredist\2022'
$dxPath = 'SOFTWARE\Valve\Steam\Apps\CommonRedist\DirectX\Jun2010'
$vc2022Version = '14.51.36247.0'
$registryViews = @([Microsoft.Win32.RegistryView]::Registry64,
                  [Microsoft.Win32.RegistryView]::Registry32)

function Test-RunKey {
    param(
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][string[]]$Values
    )
    foreach ($view in $registryViews) {
        $machine = [Microsoft.Win32.RegistryKey]::OpenBaseKey(
            [Microsoft.Win32.RegistryHive]::LocalMachine, $view)
        try {
            $key = $machine.OpenSubKey($Path)
            try {
                if (!$key) { return $false }
                foreach ($value in $Values) {
                    if ($key.GetValue($value) -ne 1) { return $false }
                }
            } finally {
                if ($key) { $key.Dispose() }
            }
        } finally {
            $machine.Dispose()
        }
    }
    return $true
}

function Set-RunKey {
    param(
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][string[]]$Values
    )
    foreach ($view in $registryViews) {
        $machine = [Microsoft.Win32.RegistryKey]::OpenBaseKey(
            [Microsoft.Win32.RegistryHive]::LocalMachine, $view)
        try {
            $key = $machine.CreateSubKey($Path)
            try {
                foreach ($value in $Values) {
                    $key.SetValue(
                        $value, 1, [Microsoft.Win32.RegistryValueKind]::DWord)
                }
            } finally {
                $key.Dispose()
            }
        } finally {
            $machine.Dispose()
        }
    }
}

function Test-CoreFiles {
    param(
        [Parameter(Mandatory)][string[]]$Directories,
        [Parameter(Mandatory)][string[]]$Names
    )
    foreach ($directory in $Directories) {
        foreach ($name in $Names) {
            if (!(Test-Path -LiteralPath (Join-Path $directory $name) -PathType Leaf)) {
                return $false
            }
        }
    }
    return $true
}

function Test-PrerequisitesReady {
    $system32 = Join-Path $env:SystemRoot 'System32'
    $sysWow64 = Join-Path $env:SystemRoot 'SysWOW64'
    return (Test-RunKey $vc2010Path @('x86', 'x64')) -and
        (Test-RunKey $vc2022Path @("x86 $vc2022Version", "x64 $vc2022Version")) -and
        (Test-RunKey $dxPath @('dxsetup')) -and
        (Test-CoreFiles @($system32, $sysWow64) @('msvcr100.dll', 'msvcp100.dll')) -and
        (Test-CoreFiles @($system32, $sysWow64) @('vcruntime140.dll', 'msvcp140.dll')) -and
        (Test-CoreFiles @($system32, $sysWow64) @('d3dx9_43.dll'))
}

function Assert-MicrosoftInstaller {
    param([Parameter(Mandatory)][string]$Path)
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -or
            ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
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
        [Parameter(Mandatory)][string]$Name,
        [int[]]$AllowedExitCodes = @(0, 1638, 3010)
    )
    $process = Start-Process -FilePath $Path -ArgumentList $Arguments `
        -PassThru -WindowStyle Hidden
    if (!$process.WaitForExit($TimeoutMs)) {
        Stop-Process -InputObject $process -Force
        throw "$Name did not finish installing."
    }
    $process.Refresh()
    if ($process.ExitCode -notin $AllowedExitCodes) {
        throw "$Name failed to install with exit code $($process.ExitCode)."
    }
    return $process.ExitCode
}

if (Test-PrerequisitesReady) {
    'STEAM_COMMON_REDIST_READY'
    return
}

$steamRoots = @()
if ($SteamRoot) {
    $root = Get-Item -LiteralPath $SteamRoot -Force
    if (!$root.PSIsContainer -or
            ($root.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected Steam installation root.'
    }
    $steamRoots += $root.FullName
}
$systemSteam = Join-Path ${env:ProgramFiles(x86)} 'Steam'
if ($systemSteam -and $systemSteam -notin $steamRoots) {
    $steamRoots += $systemSteam
}
foreach ($candidate in @('P:\Profile\Steam', 'G:\Profile\Steam')) {
    if ((Test-Path -LiteralPath $candidate -PathType Container) -and
            $candidate -notin $steamRoots) {
        $steamRoots += $candidate
    }
}

foreach ($candidate in @($steamRoots)) {
    $libraryFile = Join-Path $candidate 'steamapps\libraryfolders.vdf'
    if (!(Test-Path -LiteralPath $libraryFile -PathType Leaf)) { continue }
    $libraryText = [IO.File]::ReadAllText($libraryFile)
    foreach ($match in [regex]::Matches($libraryText, '"path"\s+"([^"]+)"')) {
        $libraryRoot = $match.Groups[1].Value.Replace('\\', '\')
        if ($libraryRoot -notin $steamRoots -and
                (Test-Path -LiteralPath (Join-Path $libraryRoot 'steamapps') -PathType Container)) {
            $steamRoots += $libraryRoot
        }
    }
}

$redist = $null
foreach ($candidate in $steamRoots) {
    $path = Join-Path $candidate 'steamapps\common\Steamworks Shared\_CommonRedist'
    if (Test-Path -LiteralPath $path -PathType Container) {
        $redist = $path
        break
    }
}
$bundle = Join-Path $PSScriptRoot 'WindowsRedist'
function Resolve-Installer {
    param([string[]]$Candidates)
    foreach ($candidate in $Candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return $candidate
        }
    }
    throw "Missing Steam prerequisite installer: $($Candidates -join ', ')"
}

$vc2010Files = @()
$vc2022Files = @()
$directXInstaller = $null
if ($redist) {
    $vc2010Files = @(
        Resolve-Installer @((Join-Path $redist 'vcredist\2010\vcredist_x86.exe'),
                            (Join-Path $bundle 'vcredist_2010_x86.exe'))
        Resolve-Installer @((Join-Path $redist 'vcredist\2010\vcredist_x64.exe'),
                            (Join-Path $bundle 'vcredist_2010_x64.exe'))
    )
    $vc2022Files = @(
        Resolve-Installer @((Join-Path $redist 'vcredist\2022\VC_redist.x86.exe'),
                            (Join-Path $redist 'vcredist\2022\vc_redist.x86.exe'),
                            (Join-Path $bundle 'VC_redist.x86.exe'))
        Resolve-Installer @((Join-Path $redist 'vcredist\2022\VC_redist.x64.exe'),
                            (Join-Path $redist 'vcredist\2022\vc_redist.x64.exe'),
                            (Join-Path $bundle 'VC_redist.x64.exe'))
    )
    $directXInstaller = Resolve-Installer @(
        (Join-Path $redist 'DirectX\Jun2010\DXSETUP.exe'))
} else {
    $vc2010Files = @(
        Resolve-Installer @((Join-Path $bundle 'vcredist_2010_x86.exe'))
        Resolve-Installer @((Join-Path $bundle 'vcredist_2010_x64.exe'))
    )
    $vc2022Files = @(
        Resolve-Installer @((Join-Path $bundle 'VC_redist.x86.exe'))
        Resolve-Installer @((Join-Path $bundle 'VC_redist.x64.exe'))
    )
    $directXArchive = Join-Path $bundle 'directx_Jun2010_redist.exe'
    if (!(Test-Path -LiteralPath $directXArchive -PathType Leaf)) {
        throw 'Missing DirectX Jun2010 package.'
    }
    $directXExtract = Join-Path $env:ProgramData 'CloudGamingDirectXJun2010'
    Remove-Item -LiteralPath $directXExtract -Recurse -Force -ErrorAction SilentlyContinue
    Assert-MicrosoftInstaller $directXArchive
    Invoke-SilentInstaller $directXArchive @('/Q', "/T:$directXExtract") 180000 `
        'DirectX package extraction' | Out-Null
    $directXFiles = @(Get-ChildItem -LiteralPath $directXExtract `
        -Filter 'DXSETUP.exe' -File -Recurse)
    if ($directXFiles.Count -ne 1) {
        throw 'The signed DirectX package did not extract one setup executable.'
    }
    $directXInstaller = $directXFiles[0].FullName
}
foreach ($installer in @($vc2010Files + $vc2022Files + $directXInstaller)) {
    Assert-MicrosoftInstaller $installer
}

# Steam's 228980 runasadmin.vdf requires VC++ 2010 and the current
# 14.51 VC++ redistributable. Install the signed packages as SYSTEM and only
# then record the exact markers that suppress the per-game consent prompt.
foreach ($installer in $vc2010Files) {
    Invoke-SilentInstaller $installer @('/quiet', '/norestart') 180000 `
        'VC++ 2010' | Out-Null
}
foreach ($installer in $vc2022Files) {
    Invoke-SilentInstaller $installer @('/install', '/quiet', '/norestart') 180000 `
        'VC++ 2015-2022' | Out-Null
}
Invoke-SilentInstaller $directXInstaller @('/silent') 240000 'DirectX Jun2010' `
    -AllowedExitCodes @(0, -9, 1638, 3010) | Out-Null

Set-RunKey $vc2010Path @('x86', 'x64')
Set-RunKey $vc2022Path @("x86 $vc2022Version", "x64 $vc2022Version")
Set-RunKey $dxPath @('dxsetup')

if (!(Test-RunKey $vc2010Path @('x86', 'x64')) -or
        !(Test-RunKey $vc2022Path @("x86 $vc2022Version", "x64 $vc2022Version")) -or
        !(Test-RunKey $dxPath @('dxsetup'))) {
    throw 'Steam common redistributable completion keys were not recorded.'
}
$system32 = Join-Path $env:SystemRoot 'System32'
$sysWow64 = Join-Path $env:SystemRoot 'SysWOW64'
$missingRuntime = @()
foreach ($directory in @($system32, $sysWow64)) {
    foreach ($name in @('msvcr100.dll', 'msvcp100.dll', 'vcruntime140.dll',
            'msvcp140.dll', 'd3dx9_43.dll')) {
        $path = Join-Path $directory $name
        if (!(Test-Path -LiteralPath $path -PathType Leaf)) {
            $missingRuntime += $path
        }
    }
}
if ($missingRuntime.Count) {
    throw "Steam prerequisite runtime files missing: $($missingRuntime -join ', ')"
}
'STEAM_COMMON_REDIST_READY'
