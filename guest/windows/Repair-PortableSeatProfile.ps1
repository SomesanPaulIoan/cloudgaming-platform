# Re-seed a portable profile from the same account's initialized local profile.
#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$SeatUser
)
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18') {
    throw 'The portable profile repair must run as LocalSystem'
}
$user = Get-LocalUser -Name $SeatUser
if (!$user.Enabled -or
        $user.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {
    throw 'Expected an enabled limited seat account'
}
$hivePath = "Registry::HKEY_USERS\$($user.SID.Value)"
if (Test-Path -LiteralPath $hivePath) {
    throw 'The seat account must be logged off before profile repair'
}
$source = Join-Path $env:SystemDrive "Users\$SeatUser"
$sourceHive = Join-Path $source 'NTUSER.DAT'
$sourceClass = Join-Path $source 'AppData\Local\Microsoft\Windows\UsrClass.dat'
if (!(Test-Path -LiteralPath $sourceHive -PathType Leaf) -or
        !(Test-Path -LiteralPath $sourceClass -PathType Leaf)) {
    throw 'The native seat profile is not initialized'
}
if ((Get-Item -LiteralPath $sourceHive -Force).Length -lt 65536 -or
        (Get-Item -LiteralPath $sourceClass -Force).Length -lt 65536) {
    throw 'The native seat profile registry hives are incomplete'
}
$volume = Get-Volume -DriveLetter P
if ($volume.FileSystem -ne 'NTFS' -or $volume.FileSystemLabel -cne 'PCG-PROFILE') {
    throw 'Expected the active protected profile volume'
}
$target = 'P:\Profile\Windows'
$backup = 'P:\Profile\RepairBackup'
$null = [IO.Directory]::CreateDirectory($backup)
$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$targetBackup = Join-Path $backup "windows-$stamp"
$hadTarget = Test-Path -LiteralPath $target -PathType Container
$log = Join-Path 'C:\ProgramData\CloudGamingV2' "repair-robocopy-$stamp.log"
$null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($log))
if ($hadTarget) {
    Move-Item -LiteralPath $target -Destination $targetBackup
}
$null = [IO.Directory]::CreateDirectory($target)
try {
    & robocopy.exe $source $target /E /COPY:DAT /DCOPY:DA /XJ /R:1 /W:1 `
        /XD (Join-Path $source 'AppData\Local\Temp') `
        (Join-Path $source 'AppData\Local\Microsoft\Windows\INetCache') `
        (Join-Path $source 'AppData\Local\Microsoft\WindowsApps') `
        /NFL /NDL /NJH /NJS /NP /LOG:$log | Out-Null
    $copyCode = $LASTEXITCODE
    if ($copyCode -ge 8) {
        $failures = @(Get-Content -LiteralPath $log -ErrorAction SilentlyContinue |
            Where-Object { $_ -match 'ERROR|FAILED|Access is denied|could not' } |
            Select-Object -Last 12) -join ' | '
        throw "The native Windows profile could not be copied (robocopy $copyCode): $failures"
    }
} catch {
    if (Test-Path -LiteralPath $target) {
        Remove-Item -LiteralPath $target -Recurse -Force
    }
    if ($hadTarget -and (Test-Path -LiteralPath $targetBackup)) {
        Move-Item -LiteralPath $targetBackup -Destination $target
    }
    throw
}
$profile = Get-Item -LiteralPath $target -Force
if (!$profile.PSIsContainer -or ($profile.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'The repaired portable profile path is invalid'
}
$targetHive = Join-Path $target 'NTUSER.DAT'
$targetClass = Join-Path $target 'AppData\Local\Microsoft\Windows\UsrClass.dat'
if (!(Test-Path -LiteralPath $targetHive -PathType Leaf) -or
        !(Test-Path -LiteralPath $targetClass -PathType Leaf) -or
        (Get-Item -LiteralPath $targetHive -Force).Length -ne
            (Get-Item -LiteralPath $sourceHive -Force).Length -or
        (Get-Item -LiteralPath $targetClass -Force).Length -ne
            (Get-Item -LiteralPath $sourceClass -Force).Length) {
    throw 'The repaired portable registry hives do not match the native profile'
}
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetAccessRuleProtection($true, $false)
$acl.SetOwner($user.SID)
foreach ($sid in @($user.SID, [Security.Principal.SecurityIdentifier]::new('S-1-5-18'),
                    [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544'))) {
    $rule = [Security.AccessControl.FileSystemAccessRule]::new(
        $sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}
Set-Acl -LiteralPath $target -AclObject $acl
& icacls.exe $target /grant ('*' + $user.SID.Value + ':(OI)(CI)F') '/T' '/C' '/Q' | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw 'The repaired portable profile ACL could not be applied'
}
'PORTABLE_PROFILE_RESEEDED'
