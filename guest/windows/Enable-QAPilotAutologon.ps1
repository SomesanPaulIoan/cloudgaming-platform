# Run as LocalSystem via the private QEMU guest agent. Input is the QA password on stdin.
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18') {
    throw 'The pilot autologon setup requires the local guest agent.'
}
$account = Get-LocalUser -Name 'pcgqa'
if (!$account.Enabled -or (Get-CimInstance Win32_ComputerSystem).PartOfDomain) {
    throw 'Expected the enabled, standalone pilot account.'
}
$administrators = Get-LocalGroup -SID 'S-1-5-32-544'
if (Get-LocalGroupMember -Group $administrators | Where-Object { $_.SID -eq $account.SID }) {
    throw 'The interactive pilot account must be a standard user.'
}
$path = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$previous = Get-ItemProperty -LiteralPath $path
if ($previous.DefaultPassword -or ($previous.AutoAdminLogon -eq '1' -and $previous.DefaultUserName -ne 'pcgqa')) {
    throw 'Unexpected existing automatic logon configuration.'
}
Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;

public static class QAPilotLogon {
    [StructLayout(LayoutKind.Sequential)]
    private struct PolicyAttributes {
        public uint Length;
        public IntPtr Root, Name;
        public uint Attributes;
        public IntPtr SecurityDescriptor, SecurityQuality;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct Text {
        public ushort Length, MaximumLength;
        public IntPtr Buffer;
        public Text(string value) {
            Length = checked((ushort)(value.Length * 2));
            MaximumLength = checked((ushort)(Length + 2));
            Buffer = Marshal.StringToHGlobalUni(value);
        }
    }
    [DllImport("advapi32", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool LogonUser(string user, string domain, string password, int type, int provider, out IntPtr token);
    [DllImport("kernel32")] private static extern bool CloseHandle(IntPtr handle);
    [DllImport("advapi32")] private static extern uint LsaOpenPolicy(IntPtr system, ref PolicyAttributes attributes, uint access, out IntPtr handle);
    [DllImport("advapi32")] private static extern uint LsaStorePrivateData(IntPtr handle, ref Text key, ref Text value);
    [DllImport("advapi32")] private static extern uint LsaClose(IntPtr handle);
    [DllImport("advapi32")] private static extern int LsaNtStatusToWinError(uint status);
    private static void Check(uint status) {
        if (status != 0) throw new Win32Exception(LsaNtStatusToWinError(status));
    }
    public static void Configure(string password) {
        IntPtr token;
        if (!LogonUser("pcgqa", ".", password, 2, 0, out token))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        CloseHandle(token);
        var attributes = new PolicyAttributes();
        attributes.Length = (uint)Marshal.SizeOf(attributes);
        IntPtr policy;
        Check(LsaOpenPolicy(IntPtr.Zero, ref attributes, 0x20, out policy));
        var key = new Text("DefaultPassword");
        var secret = new Text(password);
        try {
            Check(LsaStorePrivateData(policy, ref key, ref secret));
        } finally {
            Marshal.ZeroFreeGlobalAllocUnicode(secret.Buffer);
            Marshal.FreeHGlobal(key.Buffer);
            LsaClose(policy);
        }
    }
}
'@
$password = [Console]::In.ReadToEnd()
if ([string]::IsNullOrWhiteSpace($password) -or $password.Length -gt 256) {
    throw 'Invalid pilot password input.'
}
[QAPilotLogon]::Configure($password)
Remove-Variable password
Set-ItemProperty -LiteralPath $path -Name DefaultUserName -Value 'pcgqa'
Set-ItemProperty -LiteralPath $path -Name DefaultDomainName -Value $env:COMPUTERNAME
Set-ItemProperty -LiteralPath $path -Name AutoAdminLogon -Value '1'
'QA_AUTOLOGON_CONFIGURED'
