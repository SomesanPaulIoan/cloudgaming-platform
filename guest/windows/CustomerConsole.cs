// Run an approved process in the already logged-in, limited console session.
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;

public static class CustomerConsole {
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    struct Startup {
        public int cb;
        public string lpReserved, lpDesktop, lpTitle;
        public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
        public short wShowWindow, cbReserved2;
        public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct ProcessInfo {
        public IntPtr process, thread;
        public int pid, tid;
    }

    [DllImport("kernel32.dll")]
    static extern uint WTSGetActiveConsoleSessionId();
    [DllImport("wtsapi32.dll", SetLastError=true)]
    static extern bool WTSQueryUserToken(uint session, out IntPtr token);
    [DllImport("wtsapi32.dll", SetLastError=true)]
    static extern bool WTSLogoffSession(IntPtr server, uint session, bool wait);
    [DllImport("userenv.dll", SetLastError=true)]
    static extern bool CreateEnvironmentBlock(out IntPtr environment, IntPtr token, bool inherit);
    [DllImport("userenv.dll")]
    static extern bool DestroyEnvironmentBlock(IntPtr environment);
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool CreateProcessAsUser(IntPtr token, string application, StringBuilder command,
        IntPtr processSecurity, IntPtr threadSecurity, bool inheritHandles, uint flags,
        IntPtr environment, string directory, ref Startup startup, out ProcessInfo process);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern uint WaitForSingleObject(IntPtr handle, uint timeout);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool GetExitCodeProcess(IntPtr process, out int code);
    [DllImport("kernel32.dll")]
    static extern bool TerminateProcess(IntPtr process, uint code);

    public static string DescribeConsole(string seatSid) {
        using (var caller = WindowsIdentity.GetCurrent()) {
            if (!caller.IsSystem) throw new InvalidOperationException("LocalSystem console controller required");
        }
        uint session = WTSGetActiveConsoleSessionId();
        if (session == 0 || session == UInt32.MaxValue) return "no-active-console";
        IntPtr token;
        if (!WTSQueryUserToken(session, out token))
            return "session-" + session + "-token-error-" + Marshal.GetLastWin32Error();
        try {
            using (var identity = new WindowsIdentity(token)) {
                if (identity.User == null) return "session-" + session + "-no-sid";
                if (identity.User.Value != seatSid) return "session-" + session + "-different-user";
                return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator)
                    ? "session-" + session + "-administrator" : "session-" + session + "-verified";
            }
        } finally { CloseHandle(token); }
    }

    public static bool IsOwnedBy(string seatSid) {
        using (var caller = WindowsIdentity.GetCurrent()) {
            if (!caller.IsSystem) throw new InvalidOperationException("LocalSystem console controller required");
        }
        uint session = WTSGetActiveConsoleSessionId();
        if (session == 0 || session == UInt32.MaxValue) return false;
        IntPtr token;
        if (!WTSQueryUserToken(session, out token)) {
            int error = Marshal.GetLastWin32Error();
            if (error == 1008) return false;
            throw new Win32Exception(error);
        }
        try {
            using (var identity = new WindowsIdentity(token))
                return identity.User != null && identity.User.Value == seatSid &&
                    !new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
        } finally { CloseHandle(token); }
    }

    public static void LogoffIfOwned(string seatSid) {
        using (var caller = WindowsIdentity.GetCurrent()) {
            if (!caller.IsSystem) throw new InvalidOperationException("LocalSystem console controller required");
        }
        uint session = WTSGetActiveConsoleSessionId();
        if (session == 0 || session == UInt32.MaxValue)
            throw new InvalidOperationException("Could not verify the Windows console");
        IntPtr token;
        if (!WTSQueryUserToken(session, out token)) {
            int error = Marshal.GetLastWin32Error();
            if (error == 1008) return; // Windows reports no signed-in console user.
            throw new Win32Exception(error);
        }
        try {
            using (var identity = new WindowsIdentity(token)) {
                if (identity.User == null || identity.User.Value != seatSid ||
                    new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                    throw new InvalidOperationException("Refused to log off a different Windows user");
            }
            if (!WTSLogoffSession(IntPtr.Zero, session, true))
                throw new Win32Exception(Marshal.GetLastWin32Error());
        } finally { CloseHandle(token); }
    }

    public static int Run(string seatSid, string application, string arguments, int waitMs) {
        using (var caller = WindowsIdentity.GetCurrent()) {
            if (!caller.IsSystem) throw new InvalidOperationException("LocalSystem console controller required");
        }
        uint session = WTSGetActiveConsoleSessionId();
        if (session == 0 || session == UInt32.MaxValue)
            throw new InvalidOperationException("An active Windows console is required");
        IntPtr token;
        if (!WTSQueryUserToken(session, out token)) throw new Win32Exception(Marshal.GetLastWin32Error());
        try {
            using (var identity = new WindowsIdentity(token)) {
                if (identity.User == null || identity.User.Value != seatSid ||
                    new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                    throw new InvalidOperationException("The active console does not belong to the limited seat");
            }
            IntPtr environment;
            if (!CreateEnvironmentBlock(out environment, token, false))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            try {
                var startup = new Startup {
                    cb = Marshal.SizeOf(typeof(Startup)),
                    lpDesktop = @"winsta0\default"
                };
                var command = new StringBuilder("\"" + application + "\" " + arguments);
                ProcessInfo process;
                if (!CreateProcessAsUser(token, application, command, IntPtr.Zero, IntPtr.Zero,
                                         false, 0x400, environment, null, ref startup, out process))
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                try {
                    if (waitMs == 0) return process.pid;
                    if (WaitForSingleObject(process.process, (uint)waitMs) != 0) {
                        TerminateProcess(process.process, 1);
                        throw new TimeoutException("Approved Windows console action timed out");
                    }
                    int result;
                    if (!GetExitCodeProcess(process.process, out result))
                        throw new Win32Exception(Marshal.GetLastWin32Error());
                    return result;
                } finally {
                    CloseHandle(process.thread);
                    CloseHandle(process.process);
                }
            } finally { DestroyEnvironmentBlock(environment); }
        } finally { CloseHandle(token); }
    }
}
