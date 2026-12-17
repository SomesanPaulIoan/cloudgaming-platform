#Requires -RunAsAdministrator
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18') {
    throw 'Developer profile initialization requires LocalSystem.'
}
$assets = 'C:\Program Files\CloudGaming\Customer'
Add-Type -Path (Join-Path $assets 'CustomerConsole.cs')
$idle = Get-LocalUser -Name 'pcg-idle'
$developer = Get-LocalUser -Name 'pcg-dev'
if (!$idle -or !$idle.Enabled -or !$developer -or !$developer.Enabled -or
        $developer.SID -notin @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {
    throw 'The developer and idle accounts are not ready.'
}
$native = Join-Path $env:SystemDrive 'Users\pcg-dev'
if ((Test-Path -LiteralPath (Join-Path $native 'NTUSER.DAT') -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $native 'AppData\Local\Microsoft\Windows\UsrClass.dat') -PathType Leaf) -and
        [CustomerConsole]::IsOwnedBy($idle.SID.Value)) {
    'DEVELOPER_PROFILE_INITIALIZED'
    return
}
if (![CustomerConsole]::IsOwnedBy($idle.SID.Value)) {
    throw 'Expected the idle account to own the boot console.'
}
$winlogon = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$current = Get-ItemProperty -LiteralPath $winlogon
if ($current.DefaultPassword -or
        ($current.AutoAdminLogon -eq '1' -and $current.DefaultUserName -cne 'pcg-idle')) {
    throw 'Unexpected automatic logon configuration before developer profile initialization.'
}
Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '0'
Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '0'
$developerArmed = & (Join-Path $assets 'Enable-QAPilotAutologon.ps1') -SeatUser 'pcg-dev' `
    -AllowDeveloperAdministrator -UseStoredSeatPassword
if (($developerArmed -join "`n").Trim() -cne 'CUSTOMER_AUTOLOGON_CONFIGURED') {
    throw 'Could not arm the developer console.'
}
$developerSwitch = & (Join-Path $assets 'Switch-PortableSeatConsole.ps1') -SourceUser 'pcg-idle' `
    -TargetUser 'pcg-dev' -DeveloperTarget
if (($developerSwitch -join "`n") -notmatch '(?m)^PORTABLE_CONSOLE_SWITCHED$' -or
        ![CustomerConsole]::IsDeveloperOwnedBy($developer.SID.Value)) {
    throw 'The developer profile did not initialize.'
}
if (!(Test-Path -LiteralPath (Join-Path $native 'NTUSER.DAT') -PathType Leaf)) {
    throw 'The native developer profile hive is missing.'
}
$idleArmed = & (Join-Path $assets 'Enable-QAPilotAutologon.ps1') -SeatUser 'pcg-idle' `
    -UseStoredSeatPassword
if (($idleArmed -join "`n").Trim() -cne 'CUSTOMER_AUTOLOGON_CONFIGURED') {
    throw 'Could not arm the idle console.'
}
$idleSwitch = & (Join-Path $assets 'Switch-PortableSeatConsole.ps1') -SourceUser 'pcg-dev' `
    -TargetUser 'pcg-idle' -DeveloperSource
if (($idleSwitch -join "`n") -notmatch '(?m)^PORTABLE_CONSOLE_SWITCHED$' -or
        ![CustomerConsole]::IsOwnedBy($idle.SID.Value)) {
    throw 'The idle console could not be restored.'
}
'DEVELOPER_PROFILE_INITIALIZED'
