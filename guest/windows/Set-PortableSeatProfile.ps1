#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Bind','Unbind')][string]$Action,
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$SeatUser
)
$ErrorActionPreference = 'Stop'
$user = Get-LocalUser -Name $SeatUser
$sid = $user.SID.Value
if (!$user.Enabled -or $user.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {
    throw 'Expected an enabled limited seat account'
}
if ((Test-Path "Registry::HKEY_USERS\$sid") -or
    (Get-CimInstance Win32_UserProfile -Filter "SID='$sid'" | Where-Object Loaded)) {
    throw 'The Windows user must be logged off before changing the profile'
}
$base = Join-Path (Join-Path $env:SystemDrive 'Users') $SeatUser
$portable = 'P:\Profile\Windows'
$key = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$sid"
if (!(Test-Path -LiteralPath $key)) { throw 'The Windows seat account needs an initialized base profile' }
$current = (Get-ItemProperty -LiteralPath $key -Name ProfileImagePath).ProfileImagePath
$expected = if ($Action -eq 'Bind') { $base } else { $portable }
$target = if ($Action -eq 'Bind') { $portable } else { $base }
if ($current -ne $expected -and $current -ne $target) {
    throw 'The Windows profile points outside its approved paths'
}
if ($Action -eq 'Bind') {
    $volume = Get-Volume -DriveLetter P
    $parent = Get-Item -LiteralPath 'P:\Profile' -Force
    if ($volume.FileSystem -ne 'NTFS' -or $volume.FileSystemLabel -cne 'PCG-PROFILE' -or
            ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            !(Get-Acl -LiteralPath $parent.FullName).AreAccessRulesProtected) {
        throw 'Expected the active protected PCG profile volume'
    }
    if (Test-Path -LiteralPath $portable) {
        $item = Get-Item -LiteralPath $portable -Force
        if (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'The portable user path is invalid'
        }
    }
    else {
        # Seed the portable profile from the seat's already-initialized native
        # profile when it exists. A raw C:\Users\Default copy has never been
        # through User Profile Service first-logon, and that first logon on the
        # P: volume stalls the console switch. The initialized native profile
        # (created once by Initialize-QACustomerProfile.ps1) carries NTUSER.DAT,
        # UsrClass.dat and a ready AppData tree so the portable logon completes
        # in seconds. Default remains a fallback only for the golden-image
        # bootstrap that precedes the one-time native initialization.
        $native = Join-Path (Join-Path $env:SystemDrive 'Users') $SeatUser
        $nativeUsrClass = Join-Path $native 'AppData\Local\Microsoft\Windows\UsrClass.dat'
        if ((Test-Path -LiteralPath (Join-Path $native 'NTUSER.DAT') -PathType Leaf) -and
                (Test-Path -LiteralPath $nativeUsrClass -PathType Leaf)) {
            $seedSource = $native
        } else {
            $seedSource = Join-Path (Join-Path $env:SystemDrive 'Users') 'Default'
        }
        $sourceProfile = Get-Item -LiteralPath $seedSource -Force
        if (!$sourceProfile.PSIsContainer -or ($sourceProfile.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                !(Test-Path -LiteralPath (Join-Path $seedSource 'NTUSER.DAT') -PathType Leaf)) {
            throw 'Windows profile seed is unavailable'
        }
        $seed = Join-Path $parent.FullName ('.windows-seed-' + [Guid]::NewGuid().ToString('N'))
        $null = [IO.Directory]::CreateDirectory($seed)
        try {
            # Drop per-session caches so the template stays small, clean and
            # free of any user-identifying or Steam/DPAPI-adjacent transient
            # data. These directories are regenerated on first logon.
            $exclude = @(
                'AppData\Local\Microsoft\Windows\WebCache',
                'AppData\Local\Microsoft\Windows\INetCache',
                'AppData\Local\Microsoft\Windows\Explorer',
                'AppData\Local\Microsoft\Windows\Caches',
                'AppData\Local\Microsoft\Windows\WER',
                'AppData\Local\Microsoft\Windows\Notifications',
                'AppData\Local\Temp',
                'AppData\Roaming\Microsoft\Windows\Recent',
                'AppData\Local\Microsoft\Windows\History',
                'AppData\Local\Microsoft\Windows\Burn',
                'AppData\Local\Microsoft\Windows\CD Burning'
            )
            $excludeArgs = foreach ($item in $exclude) {
                $full = Join-Path $seedSource $item
                if (Test-Path -LiteralPath $full) { '/XD'; $full }
            }
            & robocopy.exe $seedSource $seed /E /COPY:DAT /DCOPY:DA /XJ /R:1 /W:1 `
                /NFL /NDL /NJH /NJS @excludeArgs | Out-Null
            if ($LASTEXITCODE -ge 8 -or !(Test-Path -LiteralPath (Join-Path $seed 'NTUSER.DAT') -PathType Leaf)) {
                throw 'Could not initialize the portable Windows profile'
            }
            [IO.Directory]::Move($seed, $portable)
        } finally {
            if (Test-Path -LiteralPath $seed) { Remove-Item -LiteralPath $seed -Recurse -Force }
        }
    }
    $profileAcl = [Security.AccessControl.DirectorySecurity]::new()
    $profileAcl.SetAccessRuleProtection($true, $false)
    $profileAcl.SetOwner($user.SID)
    foreach ($principal in @($user.SID, [Security.Principal.SecurityIdentifier]::new('S-1-5-18'),
                            [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544'))) {
        $rule = [Security.AccessControl.FileSystemAccessRule]::new(
            $principal, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $profileAcl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $portable -AclObject $profileAcl
    $aclMarker = Join-Path $parent.FullName '.profile-acl-ready'
    if (!(Test-Path -LiteralPath $aclMarker -PathType Leaf)) {
        & icacls.exe $portable /grant ('*' + $user.SID.Value + ':(OI)(CI)F') /T /C /Q | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Could not grant the seat access to its portable profile' }
        [IO.File]::WriteAllText($aclMarker, 'ready')
    }
    $hive = Get-Item -LiteralPath (Join-Path $portable 'NTUSER.DAT') -Force
    if ($hive.PSIsContainer -or ($hive.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected portable Windows registry hive'
    }
    $repair = 'CloudGamingProfileRepair'
    $repairRoot = "HKU\$repair"
    if (Test-Path -LiteralPath "Registry::$repairRoot") {
        throw 'The profile repair hive is already loaded'
    }
    & "$env:SystemRoot\System32\reg.exe" load $repairRoot $hive.FullName | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw 'The portable Windows registry hive could not be opened for repair'
    }
    try {
        $folders = @{
            'AppData' = '%USERPROFILE%\AppData\Roaming'
            'Local AppData' = '%USERPROFILE%\AppData\Local'
            'Desktop' = '%USERPROFILE%\Desktop'
            'Personal' = '%USERPROFILE%\Documents'
            'My Music' = '%USERPROFILE%\Music'
            'My Pictures' = '%USERPROFILE%\Pictures'
            'My Video' = '%USERPROFILE%\Videos'
            'Favorites' = '%USERPROFILE%\Favorites'
            'Programs' = '%USERPROFILE%\AppData\Roaming\Microsoft\Windows\Start Menu\Programs'
            'Start Menu' = '%USERPROFILE%\AppData\Roaming\Microsoft\Windows\Start Menu'
            'Startup' = '%USERPROFILE%\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup'
            'Templates' = '%USERPROFILE%\AppData\Roaming\Microsoft\Windows\Templates'
            '{374DE290-123F-4565-9164-39C4925E467B}' = '%USERPROFILE%\Downloads'
        }
        foreach ($keyName in @('User Shell Folders', 'Shell Folders')) {
            $path = $repair + '\Software\Microsoft\Windows\CurrentVersion\Explorer\' + $keyName
            $registryKey = [Microsoft.Win32.Registry]::Users.OpenSubKey($path, $true)
            try {
                if (!$registryKey) { throw "Missing portable profile registry key $keyName" }
                foreach ($name in $folders.Keys) {
                    $registryKey.SetValue($name, $folders[$name],
                        [Microsoft.Win32.RegistryValueKind]::ExpandString)
                }
            }
            finally {
                if ($registryKey) { $registryKey.Dispose() }
            }
        }
        # The portable account must inherit the reviewed machine shell. A
        # user-level Winlogon Shell value is ignored or applied inconsistently
        # on Windows 11 Pro logon.
        $winlogonPath = $repair + '\Software\Microsoft\Windows NT\CurrentVersion\Winlogon'
        $winlogonKey = [Microsoft.Win32.Registry]::Users.OpenSubKey($winlogonPath, $true)
        try {
            if ($winlogonKey) { $winlogonKey.DeleteValue('Shell', $false) }
        }
        finally {
            if ($winlogonKey) { $winlogonKey.Dispose() }
        }
        # Read the raw REG_EXPAND_SZ value. RegistryKey.GetValue expands the
        # environment string, which made the previous comparison invalid.
        $query = & "$env:SystemRoot\System32\reg.exe" query (
            $repairRoot + '\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders')
        if ($LASTEXITCODE -ne 0 -or
                ($query -join "`n") -notmatch 'Local AppData\s+REG_EXPAND_SZ\s+%USERPROFILE%\\AppData\\Local') {
            throw 'The portable profile shell folders were not repaired'
        }
    }
    finally {
        [gc]::Collect()
        [gc]::WaitForPendingFinalizers()
        & "$env:SystemRoot\System32\reg.exe" unload $repairRoot | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw 'The repaired portable profile registry hive could not be unloaded'
        }
    }
}
if ($current -ne $target) {
    New-ItemProperty -LiteralPath $key -Name ProfileImagePath -PropertyType ExpandString -Value $target -Force | Out-Null
}
if ((Get-ItemProperty -LiteralPath $key -Name ProfileImagePath).ProfileImagePath -ne $target) {
    throw 'Windows did not apply the requested profile location'
}
if ($Action -eq 'Bind') { 'PORTABLE_PROFILE_BOUND' } else { 'PORTABLE_PROFILE_UNBOUND' }
