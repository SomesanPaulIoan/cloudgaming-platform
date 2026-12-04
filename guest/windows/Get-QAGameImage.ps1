# Query executable identity through Windows' read-only limited process metadata API.
Add-Type @'
using System;
using System.Security.Principal;
using System.Text;
using System.Runtime.InteropServices;
public static class QAGameImage {
    [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)]
    static extern bool QueryFullProcessImageName(IntPtr process, int flags, StringBuilder path, ref int size);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    [DllImport("advapi32.dll")] static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    public static string Path(int pid) {
        IntPtr process = OpenProcess(0x1000, false, pid); // PROCESS_QUERY_LIMITED_INFORMATION
        if (process == IntPtr.Zero) return null;
        try {
            var path = new StringBuilder(32768);
            int size = path.Capacity;
            return QueryFullProcessImageName(process, 0, path, ref size) ? path.ToString() : null;
        } finally { CloseHandle(process); }
    }
    public static string OwnerSid(int pid) {
        IntPtr process = OpenProcess(0x1000, false, pid);
        if (process == IntPtr.Zero) return null;
        try {
            IntPtr token;
            if (!OpenProcessToken(process, 8, out token)) return null;
            try {
                using (var identity = new WindowsIdentity(token))
                    return identity.User == null ? null : identity.User.Value;
            } finally { CloseHandle(token); }
        } finally { CloseHandle(process); }
    }
}
'@
