// Launch a reviewed desktop process with a limited user's portable profile.
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Threading;

public static class PortableSession
{
    private static IntPtr sessionToken = IntPtr.Zero;
    private static IntPtr sessionEnvironment = IntPtr.Zero;
    private static IntPtr loadedProfile = IntPtr.Zero;

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct ProfileInfo
    {
        public int Size;
        public int Flags;
        public string UserName;
        public string ProfilePath;
        public string DefaultPath;
        public string ServerName;
        public IntPtr PolicyHandle;
        public IntPtr Profile;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct Startup
    {
        public int Size;
        public string Reserved;
        public string Desktop;
        public string Title;
        public int X;
        public int Y;
        public int XSize;
        public int YSize;
        public int XCountChars;
        public int YCountChars;
        public int FillAttribute;
        public int Flags;
        public short ShowWindow;
        public short Reserved2Size;
        public IntPtr Reserved2;
        public IntPtr StdInput;
        public IntPtr StdOutput;
        public IntPtr StdError;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ProcessInfo
    {
        public IntPtr Process;
        public IntPtr Thread;
        public int ProcessId;
        public int ThreadId;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Luid
    {
        public uint LowPart;
        public int HighPart;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct TokenPrivileges
    {
        public uint Count;
        public Luid Luid;
        public uint Attributes;
    }

    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool LogonUser(string user, string domain, string password,
        int logonType, int provider, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true)]
    private static extern bool CreateProcessAsUser(IntPtr token, string application,
        StringBuilder commandLine, IntPtr processSecurity, IntPtr threadSecurity,
        bool inheritHandles, uint flags, IntPtr environment, string directory,
        ref Startup startup, out ProcessInfo process);
    [DllImport("advapi32.dll", SetLastError = true)]
    private static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true)]
    private static extern bool LookupPrivilegeValue(string system, string name, out Luid luid);
    [DllImport("advapi32.dll", SetLastError = true)]
    private static extern bool AdjustTokenPrivileges(IntPtr token, bool disableAll,
        ref TokenPrivileges state, int length, IntPtr previous, IntPtr returnLength);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetTokenInformation(IntPtr token, int tokenInformationClass,
        ref uint tokenInformation, int tokenInformationLength);
    [DllImport("kernel32.dll")]
    private static extern uint WTSGetActiveConsoleSessionId();
    [DllImport("kernel32.dll")]
    private static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll")]
    private static extern bool CloseHandle(IntPtr handle);
    [DllImport("userenv.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool LoadUserProfile(IntPtr token, ref ProfileInfo profile);
    [DllImport("userenv.dll", SetLastError = true)]
    private static extern bool UnloadUserProfile(IntPtr token, IntPtr profile);
    [DllImport("userenv.dll", SetLastError = true)]
    private static extern bool CreateEnvironmentBlock(out IntPtr environment, IntPtr token,
        bool inherit);
    [DllImport("userenv.dll", SetLastError = true)]
    private static extern bool DestroyEnvironmentBlock(IntPtr environment);

    private static void EnablePrivilege(string name)
    {
        IntPtr token;
        if (!OpenProcessToken(GetCurrentProcess(), 0x28, out token))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        try
        {
            Luid luid;
            if (!LookupPrivilegeValue(null, name, out luid))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            var privileges = new TokenPrivileges
            {
                Count = 1,
                Luid = luid,
                Attributes = 2,
            };
            if (!AdjustTokenPrivileges(token, false, ref privileges,
                    Marshal.SizeOf(typeof(TokenPrivileges)), IntPtr.Zero, IntPtr.Zero))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            if (Marshal.GetLastWin32Error() != 0)
                throw new Win32Exception(Marshal.GetLastWin32Error());
        }
        finally
        {
            CloseHandle(token);
        }
    }

    public static int Start(string user, string password, string application,
        string arguments)
    {
        using (var caller = WindowsIdentity.GetCurrent())
        {
            if (!caller.IsSystem)
                throw new InvalidOperationException("LocalSystem session controller required");
        }
        uint session = WTSGetActiveConsoleSessionId();
        if (session == 0 || session == uint.MaxValue)
            throw new InvalidOperationException("An active console session is required");
        EnablePrivilege("SeAssignPrimaryTokenPrivilege");
        EnablePrivilege("SeIncreaseQuotaPrivilege");
        if (sessionToken == IntPtr.Zero)
        {
            IntPtr token;
            if (!LogonUser(user, ".", password, 2, 0, out token))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            sessionToken = token;
            if (!SetTokenInformation(token, 12, ref session, 4))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            var profile = new ProfileInfo
            {
                Size = Marshal.SizeOf(typeof(ProfileInfo)),
                Flags = 1,
                UserName = user,
            };
            if (!LoadUserProfile(token, ref profile))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            loadedProfile = profile.Profile;
            if (!CreateEnvironmentBlock(out sessionEnvironment, token, false))
                throw new Win32Exception(Marshal.GetLastWin32Error());
        }
        var startup = new Startup
        {
            Size = Marshal.SizeOf(typeof(Startup)),
            Desktop = @"winsta0\default",
        };
        var command = new StringBuilder("\"" + application + "\" " + arguments);
        ProcessInfo process;
        if (!CreateProcessAsUser(sessionToken, application, command, IntPtr.Zero,
                IntPtr.Zero, false, 0x400, sessionEnvironment, null, ref startup,
                out process))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        CloseHandle(process.Thread);
        CloseHandle(process.Process);
        return process.ProcessId;
    }

    public static void Stop()
    {
        if (sessionEnvironment != IntPtr.Zero)
            DestroyEnvironmentBlock(sessionEnvironment);
        if (loadedProfile != IntPtr.Zero && sessionToken != IntPtr.Zero)
            UnloadUserProfile(sessionToken, loadedProfile);
        if (sessionToken != IntPtr.Zero)
            CloseHandle(sessionToken);
        sessionEnvironment = IntPtr.Zero;
        loadedProfile = IntPtr.Zero;
        sessionToken = IntPtr.Zero;
    }
}
