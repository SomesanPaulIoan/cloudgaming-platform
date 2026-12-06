# Arm a verified one-time console logon and reboot the guest.
#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$SourceUser,
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$TargetUser,
    [switch]$PortableTarget,
    [string]$PortablePasswordFile
)
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18' -or
        $SourceUser -eq $TargetUser) {
    throw 'Expected a LocalSystem switch between distinct seat accounts'
}
$source = Get-LocalUser -Name $SourceUser
$target = Get-LocalUser -Name $TargetUser
$administrators = @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)
if (!$source.Enabled -or !$target.Enabled -or $source.SID -in $administrators -or
        $target.SID -in $administrators) {
    throw 'The console switch requires enabled limited users'
}
if (!('CustomerConsole' -as [type])) {
    Add-Type -Path (Join-Path $PSScriptRoot 'CustomerConsole.cs')
}
if (![CustomerConsole]::IsOwnedBy($source.SID.Value)) {
    throw 'Unexpected current Windows console owner'
}
if ($PortableTarget.IsPresent) {
    $key = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$($target.SID.Value)"
    if (!(Test-Path -LiteralPath $key) -or
            (Get-ItemProperty -LiteralPath $key -Name ProfileImagePath).ProfileImagePath -ne
                'P:\Profile\Windows') {
        throw 'The target Windows profile is not on the attached volume'
    }
}
$enroll = Join-Path $PSScriptRoot 'Enable-QAPilotAutologon.ps1'
$settings = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$previous = Get-ItemProperty -LiteralPath $settings
if ($previous.AutoAdminLogon -eq '1' -and $previous.DefaultUserName -cne $SourceUser) {
    throw 'Another account owns automatic sign-in'
}
Set-ItemProperty -LiteralPath $settings -Name AutoAdminLogon -Value '0'
Set-ItemProperty -LiteralPath $settings -Name ForceAutoLogon -Value '0'
if ($PortablePasswordFile) {
    & $enroll -SeatUser $TargetUser -PortablePasswordFile $PortablePasswordFile `
        -EnrollPortableSeat | Out-Null
} else {
    & $enroll -SeatUser $TargetUser -UseStoredSeatPassword | Out-Null
}
Set-ItemProperty -LiteralPath $settings -Name AutoAdminLogon -Value '1'
Set-ItemProperty -LiteralPath $settings -Name ForceAutoLogon -Value '1'
$configured = Get-ItemProperty -LiteralPath $settings
if ($configured.AutoAdminLogon -ne '1' -or $configured.ForceAutoLogon -ne '1' -or
        $configured.DefaultUserName -cne $TargetUser) {
    throw 'The one-time automatic logon was not armed'
}
'REBOOT_LOGON_ARMED'
