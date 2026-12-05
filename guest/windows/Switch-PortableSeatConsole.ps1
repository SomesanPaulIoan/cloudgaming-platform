#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$SourceUser,
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$TargetUser,
    [switch]$PortableTarget
)
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18' -or
        $SourceUser -eq $TargetUser) {
    throw 'Expected a LocalSystem switch between distinct seat accounts'
}
$source = Get-LocalUser -Name $SourceUser
$target = Get-LocalUser -Name $TargetUser
$administrators = @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)
if (!$source.Enabled -or !$target.Enabled -or $source.SID -in $administrators -or $target.SID -in $administrators) {
    throw 'The console switch requires enabled limited users'
}
$sourceHive = "Registry::HKEY_USERS\$($source.SID.Value)"
$targetHive = "Registry::HKEY_USERS\$($target.SID.Value)"
$winlogon = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$armed = Get-ItemProperty -LiteralPath $winlogon
if ($armed.AutoAdminLogon -ne '1' -or $armed.DefaultUserName -cne $TargetUser -or
        $armed.DefaultDomainName -ne $env:COMPUTERNAME -or $armed.DefaultPassword) {
    throw 'The expected local target has not been armed for a one-time console switch'
}
if (!('CustomerConsole' -as [type])) { Add-Type -Path (Join-Path $PSScriptRoot 'CustomerConsole.cs') }
if (![CustomerConsole]::IsOwnedBy($source.SID.Value) -or (Test-Path $targetHive)) {
    throw 'Unexpected current Windows console owner'
}
if ($PortableTarget) {
    $key = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$($target.SID.Value)"
    if ((Get-ItemProperty -LiteralPath $key -Name ProfileImagePath).ProfileImagePath -ne 'P:\Profile\Windows') {
        throw 'The target Windows profile is not on the attached volume'
    }
}
try {
    Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '1'
    [CustomerConsole]::LogoffIfOwned($source.SID.Value)
    $deadline = [Diagnostics.Stopwatch]::StartNew()
    while ($deadline.Elapsed.TotalSeconds -lt 180) {
        if ([CustomerConsole]::IsOwnedBy($target.SID.Value) -and (Test-Path $targetHive) -and
                !(Test-Path $sourceHive)) {
            if ($PortableTarget) {
                $profile = Get-CimInstance Win32_UserProfile -Filter "SID='$($target.SID.Value)'"
                if (!$profile.Loaded -or $profile.LocalPath -ne 'P:\Profile\Windows' -or ($profile.Status -band 1)) {
                    throw 'Target did not load the expected Windows profile'
                }
            }
            'PORTABLE_CONSOLE_SWITCHED'
            return
        }
        Start-Sleep -Seconds 1
    }
    $owned = [CustomerConsole]::IsOwnedBy($target.SID.Value)
    $targetLoaded = Test-Path $targetHive
    $sourceLoaded = Test-Path $sourceHive
    $console = [CustomerConsole]::DescribeConsole($target.SID.Value)
    $startup = @(Get-Process -Name winlogon,logonui,userinit,explorer,CloudExperienceHost -ErrorAction SilentlyContinue |
        ForEach-Object { "$($_.ProcessName):$($_.SessionId)" }) -join ','
    $gpsvc = (Get-Service gpsvc -ErrorAction SilentlyContinue).Status
    $policy = @(Get-WinEvent -LogName 'Microsoft-Windows-GroupPolicy/Operational' -MaxEvents 8 `
        -ErrorAction SilentlyContinue | ForEach-Object {
            $line = (($_.Message -split "`r?`n")[0] -replace '[^\x20-\x7e]', '?')
            "$($_.Id):$line"
        }) -join '|'
    throw "Console switch expired (target console: $owned, target hive: $targetLoaded, source hive: $sourceLoaded, console: $console, startup: $startup, gpsvc: $gpsvc, policy: $policy)"
} finally {
    Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '0'
    Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '0'
}
