#Requires -RunAsAdministrator
# One-time prewarm: log the dedicated seat in natively so Windows initializes
# C:\Users\<SeatUser> (NTUSER.DAT, UsrClass.dat, AppData). The portable profile
# is then seeded from this initialized native profile instead of a raw
# C:\Users\Default copy, which is what makes a fresh-account portable logon
# stall during the console switch.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$SeatUser,
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$IdleUser
)
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18') {
    throw 'The customer profile prewarm requires LocalSystem.'
}
$seat = Get-LocalUser -Name $SeatUser
$idle = Get-LocalUser -Name $IdleUser
$native = Join-Path (Join-Path $env:SystemDrive 'Users') $SeatUser
$usrClass = Join-Path $native 'AppData\Local\Microsoft\Windows\UsrClass.dat'
if ((Test-Path -LiteralPath (Join-Path $native 'NTUSER.DAT') -PathType Leaf) -and
        (Test-Path -LiteralPath $usrClass -PathType Leaf)) {
    'CUSTOMER_PROFILE_ALREADY_INITIALIZED'
    return
}
Add-Type -Path (Join-Path $PSScriptRoot 'CustomerConsole.cs')
$winlogon = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$enroll = Join-Path $PSScriptRoot 'Enable-QAPilotAutologon.ps1'
try {
    Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '0'
    & $enroll -SeatUser $SeatUser -UseStoredSeatPassword | Out-Null
    Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '1'
    if (![CustomerConsole]::IsOwnedBy($idle.SID.Value)) {
        # The console may already be owned by the seat from a previous partial
        # attempt. Log it off first so the arming below takes effect.
        [CustomerConsole]::LogoffIfOwned($seat.SID.Value)
    }
    [CustomerConsole]::LogoffIfOwned($idle.SID.Value)
    $deadline = [Diagnostics.Stopwatch]::StartNew()
    $tookOver = $false
    while ($deadline.Elapsed.TotalSeconds -lt 150) {
        if ([CustomerConsole]::IsOwnedBy($seat.SID.Value) -and
                (Test-Path "Registry::HKEY_USERS\$($seat.SID.Value)") -and
                (Test-Path -LiteralPath $usrClass -PathType Leaf)) {
            $tookOver = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    if (!$tookOver) { throw 'The seat did not complete its native first logon.' }
    # Return the console to the idle account so the normal idle provisioning
    # can start Pearl. The idle account's LSA DefaultPassword is already
    # enrolled by install_idle_miner, so a one-time AutoAdminLogon switch is
    # enough; the worker's Switch-PortableSeatConsole finally block mirrors
    # this when it returns a customer slot to idle.
    Set-ItemProperty -LiteralPath $winlogon -Name DefaultUserName -Value $IdleUser
    Set-ItemProperty -LiteralPath $winlogon -Name DefaultDomainName -Value $env:COMPUTERNAME
    Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '1'
    Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '1'
    [CustomerConsole]::LogoffIfOwned($seat.SID.Value)
    'CUSTOMER_PROFILE_INITIALIZED'
} finally {
    # Preserve the idle one-time autologon arm. Do not clear ForceAutoLogon
    # here; the worker clears it on the next verified switch.
    Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '1'
    Set-ItemProperty -LiteralPath $winlogon -Name DefaultUserName -Value $IdleUser
    Set-ItemProperty -LiteralPath $winlogon -Name DefaultDomainName -Value $env:COMPUTERNAME
}
