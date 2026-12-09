#Requires -RunAsAdministrator
# One-time golden-image initialization: log the seat in natively so
# C:\Users\<SeatUser>\NTUSER.DAT is a real, non-empty hive, then remove every
# autologon secret so the committed golden image stays credential-free.
# Secrets are regenerated at runtime by enroll_account / Enable-QAPilotAutologon.
[CmdletBinding()]
param([Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$SeatUser)
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18') {
    throw 'The golden profile initializer requires LocalSystem.'
}
$user = Get-LocalUser -Name $SeatUser
$native = Join-Path (Join-Path $env:SystemDrive 'Users') $SeatUser
$ntuser = Join-Path $native 'NTUSER.DAT'
$ntuserSize = 0
if (Test-Path -LiteralPath $ntuser -PathType Leaf) {
    $item = Get-Item -LiteralPath $ntuser -Force -ErrorAction SilentlyContinue
    if ($item) { $ntuserSize = $item.Length }
}
if ($ntuserSize -gt 0) {
    $alreadyInitialized = $true
} else {
    $alreadyInitialized = $false
}
$scripts = 'C:\Program Files\CloudGaming\Customer'
$winlogon = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
Add-Type -Path (Join-Path $scripts 'CustomerConsole.cs')
$seatSid = $user.SID.Value
if (!$alreadyInitialized) {
    & (Join-Path $scripts 'Enable-QAPilotAutologon.ps1') -SeatUser $SeatUser -GenerateCustomerPassword | Out-Null
    Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '1'
    foreach ($candidate in @('pcgbuild', 'pcg-idle')) {
        $other = Get-LocalUser -Name $candidate -ErrorAction SilentlyContinue
        if ($other) { [CustomerConsole]::LogoffIfOwned($other.SID.Value) }
    }
    $deadline = [Diagnostics.Stopwatch]::StartNew()
    $ok = $false
    while ($deadline.Elapsed.TotalSeconds -lt 240) {
        $ntuserSize = 0
        if (Test-Path -LiteralPath $ntuser -PathType Leaf) {
            $item = Get-Item -LiteralPath $ntuser -Force -ErrorAction SilentlyContinue
            if ($item) { $ntuserSize = $item.Length }
        }
        if ([CustomerConsole]::IsOwnedBy($seatSid) -and
                (Test-Path "Registry::HKEY_USERS\$seatSid") -and
                $ntuserSize -gt 0) {
            $ok = $true
            break
        }
        Start-Sleep -Seconds 3
    }
    if (!$ok) { throw 'The seat did not complete its native first logon.' }
}
[CustomerConsole]::LogoffIfOwned($seatSid)
Start-Sleep -Seconds 8
# Remove autologon state and the LSA DefaultPassword secret. The generated
# account password itself is reset to a placeholder by the runtime enroll step,
# so no usable credential persists in the committed image.
Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '0'
Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '0'
Set-ItemProperty -LiteralPath $winlogon -Name DefaultUserName -Value ''
Set-ItemProperty -LiteralPath $winlogon -Name DefaultDomainName -Value ''
Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
public static class GoldenLsa {
    [StructLayout(LayoutKind.Sequential)]
    private struct Attr { public uint Length; public IntPtr Root, Name; public uint Attributes; public IntPtr SecurityDescriptor, SecurityQuality; }
    [StructLayout(LayoutKind.Sequential)]
    private struct Text { public ushort Length, MaximumLength; public IntPtr Buffer; public Text(string value) { Length = checked((ushort)(value.Length*2)); MaximumLength = checked((ushort)(Length+2)); Buffer = Marshal.StringToHGlobalUni(value); } }
    [DllImport("advapi32")] private static extern uint LsaOpenPolicy(IntPtr system, ref Attr a, uint access, out IntPtr handle);
    [DllImport("advapi32")] private static extern uint LsaStorePrivateData(IntPtr handle, ref Text key, ref Text value);
    [DllImport("advapi32")] private static extern uint LsaClose(IntPtr handle);
    [DllImport("advapi32")] private static extern int LsaNtStatusToWinError(uint status);
    public static void Clear(string secret) {
        var a = new Attr(); a.Length = (uint)Marshal.SizeOf(a);
        IntPtr policy;
        uint st = LsaOpenPolicy(IntPtr.Zero, ref a, 0x20, out policy);
        if (st != 0) throw new Win32Exception(LsaNtStatusToWinError(st));
        var key = new Text(secret); var empty = new Text("");
        try { st = LsaStorePrivateData(policy, ref key, ref empty); if (st != 0) throw new Win32Exception(LsaNtStatusToWinError(st)); }
        finally { LsaClose(policy); }
    }
}
'@
[GoldenLsa]::Clear('DefaultPassword')
[GoldenLsa]::Clear("CloudGaming-PortableSeat-$SeatUser")
'GOLDEN_PROFILE_INITIALIZED'
