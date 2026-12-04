#Requires -RunAsAdministrator
[CmdletBinding()]
param([Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$SeatUser)
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18') {
    throw 'The profile cleanup must run as LocalSystem'
}
$user = Get-LocalUser -Name $SeatUser
$sid = $user.SID.Value
if ($user.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {
    throw 'Refused to log off an administrative account'
}
$settings = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$winlogon = Get-ItemProperty -LiteralPath $settings
if ($winlogon.AutoAdminLogon -eq '1' -or $winlogon.ForceAutoLogon -eq '1') {
    if ($winlogon.DefaultUserName -ne $SeatUser) { throw 'Another account owns automatic sign-in' }
    Set-ItemProperty -LiteralPath $settings -Name AutoAdminLogon -Value '0'
    Set-ItemProperty -LiteralPath $settings -Name ForceAutoLogon -Value '0'
}
$hive = "Registry::HKEY_USERS\$sid"
if (Test-Path $hive) {
    Add-Type -Path (Join-Path $PSScriptRoot 'CustomerConsole.cs')
    [CustomerConsole]::LogoffIfOwned($sid)
}
for ($i = 0; $i -lt 20; ++$i) {
    $profile = Get-CimInstance Win32_UserProfile -Filter "SID='$sid'"
    if (!(Test-Path $hive) -and !$profile.Loaded) {
        'PORTABLE_PROFILE_LOGGED_OFF'
        return
    }
    Start-Sleep -Seconds 1
}
throw 'Windows has not released the portable profile'
