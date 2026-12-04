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
        $default = Join-Path (Join-Path $env:SystemDrive 'Users') 'Default'
        $defaultProfile = Get-Item -LiteralPath $default -Force
        if (!$defaultProfile.PSIsContainer -or ($defaultProfile.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                !(Test-Path -LiteralPath (Join-Path $default 'NTUSER.DAT') -PathType Leaf)) {
            throw 'Windows default profile is unavailable'
        }
        $seed = Join-Path $parent.FullName ('.windows-seed-' + [Guid]::NewGuid().ToString('N'))
        $null = [IO.Directory]::CreateDirectory($seed)
        try {
            & robocopy.exe $default $seed /E /COPY:DAT /DCOPY:DA /XJ /R:1 /W:1 /NFL /NDL /NJH /NJS | Out-Null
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
}
if ($current -ne $target) {
    New-ItemProperty -LiteralPath $key -Name ProfileImagePath -PropertyType ExpandString -Value $target -Force | Out-Null
}
if ((Get-ItemProperty -LiteralPath $key -Name ProfileImagePath).ProfileImagePath -ne $target) {
    throw 'Windows did not apply the requested profile location'
}
if ($Action -eq 'Bind') { 'PORTABLE_PROFILE_BOUND' } else { 'PORTABLE_PROFILE_UNBOUND' }
