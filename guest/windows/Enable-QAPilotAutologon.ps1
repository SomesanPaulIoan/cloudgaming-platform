# Run as LocalSystem via QGA. Customer seat secrets are generated inside Windows.
[CmdletBinding()]
param(
    [ValidatePattern('^(pcgqa|pcg-[a-z0-9]{1,16})$')][string]$SeatUser = 'pcgqa',
    [switch]$GenerateCustomerPassword,
    [switch]$EnrollPortableSeat,
    [switch]$EnrollmentOnly,
    [switch]$UseStoredSeatPassword,
    [switch]$AllowDeveloperAdministrator,
    [string]$PortablePasswordFile
)
$ErrorActionPreference = 'Stop'
if (($EnrollPortableSeat -and !$GenerateCustomerPassword -and !$UseStoredSeatPassword -and !$PortablePasswordFile) -or
        ($EnrollmentOnly -and !$EnrollPortableSeat) -or
        ($UseStoredSeatPassword -and $GenerateCustomerPassword) -or
        ($PortablePasswordFile -and (!$EnrollPortableSeat -or $GenerateCustomerPassword -or
            $UseStoredSeatPassword)) -or
        (($EnrollPortableSeat -or $UseStoredSeatPassword) -and $SeatUser -notmatch '^pcg-')) {
    throw 'Invalid portable seat credential operation'
}
if ($AllowDeveloperAdministrator -and $SeatUser -ne 'pcg-dev') {
    throw 'Administrator enrollment is reserved for the dedicated pcg-dev account.'
}
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18') {
    throw 'The pilot autologon setup requires the local guest agent.'
}
$account = Get-LocalUser -Name $SeatUser
if (!$account.Enabled -or (Get-CimInstance Win32_ComputerSystem).PartOfDomain) {
    throw 'Expected the enabled, standalone pilot account.'
}
$administrators = Get-LocalGroup -SID 'S-1-5-32-544'
$isAdministrator = [bool](Get-LocalGroupMember -Group $administrators |
    Where-Object { $_.SID -eq $account.SID })
if ($isAdministrator -and !$AllowDeveloperAdministrator) {
    throw 'The interactive pilot account must be a standard user.'
}
if (!$isAdministrator -and $AllowDeveloperAdministrator) {
    throw 'The dedicated developer account must be a local administrator.'
}
$path = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$previous = Get-ItemProperty -LiteralPath $path
if (!$EnrollmentOnly -and
        ($previous.DefaultPassword -or ($previous.AutoAdminLogon -eq '1' -and $previous.DefaultUserName -ne $SeatUser))) {
    throw 'Unexpected existing automatic logon configuration.'
}
if (!('QAPilotLogon' -as [type])) {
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
    [DllImport("advapi32")] private static extern uint LsaRetrievePrivateData(IntPtr handle, ref Text key, out IntPtr value);
    [DllImport("advapi32")] private static extern uint LsaFreeMemory(IntPtr value);
    [DllImport("advapi32")] private static extern int LsaNtStatusToWinError(uint status);
    private static void Check(uint status) {
        if (status != 0) throw new Win32Exception(LsaNtStatusToWinError(status));
    }
    public static bool Matches(string user, string password) {
        IntPtr token;
        if (!LogonUser(user, ".", password, 2, 0, out token)) return false;
        CloseHandle(token);
        return true;
    }
    public static void Configure(string user, string password, bool enroll, bool enrollmentOnly = false) {
        IntPtr token;
        if (!LogonUser(user, ".", password, 2, 0, out token))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        CloseHandle(token);
        var attributes = new PolicyAttributes();
        attributes.Length = (uint)Marshal.SizeOf(attributes);
        IntPtr policy;
        Check(LsaOpenPolicy(IntPtr.Zero, ref attributes, 0x20, out policy));
        var key = new Text("DefaultPassword");
        var secret = new Text(password);
        try {
            if (!enrollmentOnly) Check(LsaStorePrivateData(policy, ref key, ref secret));
            if (enroll) {
                var portable = new Text("CloudGaming-PortableSeat-" + user);
                try { Check(LsaStorePrivateData(policy, ref portable, ref secret)); }
                finally { Marshal.FreeHGlobal(portable.Buffer); }
            }
        } finally {
            Marshal.ZeroFreeGlobalAllocUnicode(secret.Buffer);
            Marshal.FreeHGlobal(key.Buffer);
            LsaClose(policy);
        }
    }
    public static void ConfigureFromSeat(string user) {
        var attributes = new PolicyAttributes();
        attributes.Length = (uint)Marshal.SizeOf(attributes);
        IntPtr policy;
        Check(LsaOpenPolicy(IntPtr.Zero, ref attributes, 0x04, out policy));
        var key = new Text("CloudGaming-PortableSeat-" + user);
        IntPtr value = IntPtr.Zero;
        try {
            Check(LsaRetrievePrivateData(policy, ref key, out value));
            var secret = (Text)Marshal.PtrToStructure(value, typeof(Text));
            if (secret.Length == 0) throw new InvalidOperationException("The portable seat secret is empty");
            Configure(user, Marshal.PtrToStringUni(secret.Buffer, secret.Length / 2), false);
        } finally {
            if (value != IntPtr.Zero) LsaFreeMemory(value);
            Marshal.FreeHGlobal(key.Buffer);
            LsaClose(policy);
        }
    }
}
'@
}
if ($UseStoredSeatPassword) {
    [QAPilotLogon]::ConfigureFromSeat($SeatUser)
} elseif ($PortablePasswordFile) {
    $secretFile = Get-Item -LiteralPath $PortablePasswordFile -Force
    if ($secretFile.PSIsContainer -or
            ($secretFile.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Invalid portable seat password file.'
    }
    try {
        $password = [IO.File]::ReadAllText($secretFile.FullName)
    } finally {
        Remove-Item -LiteralPath $secretFile.FullName -Force -ErrorAction SilentlyContinue
    }
    if ([string]::IsNullOrWhiteSpace($password) -or $password.Length -gt 256) {
        throw 'Invalid portable seat password.'
    }
    if (![QAPilotLogon]::Matches($SeatUser, $password)) {
        Set-LocalUser -Name $SeatUser -Password (ConvertTo-SecureString -String $password -AsPlainText -Force)
    }
    [QAPilotLogon]::Configure($SeatUser, $password, $true, $EnrollmentOnly.IsPresent)
    $portablePasswordConfigured = $true
} elseif ($GenerateCustomerPassword) {
    if ($SeatUser -notmatch '^pcg-') { throw 'Password creation is reserved for a dedicated customer seat.' }
    $secret = [byte[]]::new(32)
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($secret)
        $password = [Convert]::ToBase64String($secret) + 'Aa9!'
        Set-LocalUser -Name $SeatUser -Password (ConvertTo-SecureString -String $password -AsPlainText -Force)
    } finally {
        [Array]::Clear($secret,0,$secret.Length)
        $generator.Dispose()
    }
} else {
    $password = [Console]::In.ReadToEnd()
}
if (!$UseStoredSeatPassword -and !$portablePasswordConfigured) {
    if ([string]::IsNullOrWhiteSpace($password) -or $password.Length -gt 256) {
        throw 'Invalid pilot password input.'
    }
    [QAPilotLogon]::Configure($SeatUser, $password, $EnrollPortableSeat.IsPresent, $EnrollmentOnly.IsPresent)
    Remove-Variable password
}
if ($EnrollmentOnly) { 'CUSTOMER_ACCOUNT_ENROLLED'; return }
Set-ItemProperty -LiteralPath $path -Name DefaultUserName -Value $SeatUser
Set-ItemProperty -LiteralPath $path -Name DefaultDomainName -Value $env:COMPUTERNAME
Set-ItemProperty -LiteralPath $path -Name AutoAdminLogon -Value '1'
if ($GenerateCustomerPassword -or $UseStoredSeatPassword) { 'CUSTOMER_AUTOLOGON_CONFIGURED' } else { 'QA_AUTOLOGON_CONFIGURED' }
