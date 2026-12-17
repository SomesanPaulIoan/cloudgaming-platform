using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

public static class QAPilotInput {
    [StructLayout(LayoutKind.Sequential)]
    public struct Mouse { public int x,y; public uint data,flags,time; public IntPtr extra; }
    [StructLayout(LayoutKind.Sequential)]
    public struct Key { public ushort vk,scan; public uint flags,time; public IntPtr extra; }
    [StructLayout(LayoutKind.Explicit)]
    public struct Payload {
        [FieldOffset(0)] public Mouse mouse;
        [FieldOffset(0)] public Key key;
    }
    [StructLayout(LayoutKind.Sequential)]
    public struct Input { public uint type; public Payload value; }
    [DllImport("user32.dll")] static extern uint SendInput(uint count, Input[] items, int size);
    [DllImport("user32.dll")] static extern uint MapVirtualKey(uint code, uint type);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr window);
    [DllImport("user32.dll")] static extern IntPtr SetActiveWindow(IntPtr window);
    [DllImport("user32.dll")] static extern bool AttachThreadInput(uint attach, uint target, bool enabled);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    delegate bool WindowVisitor(IntPtr window, IntPtr state);
    [DllImport("user32.dll")] static extern bool EnumWindows(WindowVisitor visit, IntPtr state);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr window, StringBuilder title, int length);
    [StructLayout(LayoutKind.Sequential)] struct Point { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)] struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr window, ref Point point);
    [DllImport("user32.dll")] static extern bool GetCursorPos(out Point point);
    [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] static extern int GetSystemMetrics(int index);
    public static IntPtr[] VisibleWindows(int pid) {
        var result = new List<IntPtr>();
        EnumWindows((window, state) => { if (WindowVisible(window, pid)) result.Add(window); return true; }, IntPtr.Zero);
        return result.ToArray();
    }
    public static string WindowTitle(IntPtr window) {
        var title = new StringBuilder(256);
        GetWindowText(window, title, title.Capacity);
        return title.ToString();
    }
    public static bool Foreground(IntPtr window, int pid) {
        uint owner;
        return window != IntPtr.Zero && GetForegroundWindow() == window &&
            GetWindowThreadProcessId(window, out owner) != 0 && owner == (uint)pid;
    }
    public static bool GameWindowActive(IntPtr window, int pid) {
        return Foreground(window, pid) && IsWindowVisible(window) && !IsIconic(window);
    }
    public static bool WindowVisible(IntPtr window, int pid) {
        uint owner;
        return window != IntPtr.Zero && GetWindowThreadProcessId(window, out owner) != 0 &&
            owner == (uint)pid && IsWindowVisible(window) && !IsIconic(window);
    }
    public static string ForegroundTitle() {
        IntPtr window = GetForegroundWindow();
        if (window == IntPtr.Zero) return string.Empty;
        var title = new StringBuilder(256);
        GetWindowText(window, title, title.Capacity);
        return title.ToString();
    }
    public static uint ForegroundPid() {
        IntPtr window = GetForegroundWindow();
        uint process;
        if (window == IntPtr.Zero || GetWindowThreadProcessId(window, out process) == 0)
            return 0;
        return process;
    }
    public static bool DismissForegroundNotification() {
        if (!ForegroundTitle().Equals("Notificare nouă", StringComparison.Ordinal))
            return false;
        uint process = ForegroundPid();
        if (process == 0) return false;
        try {
            using (var owner = Process.GetProcessById((int)process)) {
                owner.Kill();
                owner.WaitForExit(2000);
            }
        } catch {
            return false;
        }
        return true;
    }
    public static bool TryFocus(IntPtr window, int pid) {
        uint owner;
        if (window == IntPtr.Zero || GetWindowThreadProcessId(window, out owner) == 0 || owner != (uint)pid)
            return false;
        if (Foreground(window,pid) || SetForegroundWindow(window)) return Foreground(window,pid);
        IntPtr current = GetForegroundWindow();
        if (current == IntPtr.Zero) return false;
        uint foreground = GetWindowThreadProcessId(current, out owner);
        uint caller = GetCurrentThreadId();
        if (foreground == 0 || caller == foreground || !AttachThreadInput(caller, foreground, true))
            return false;
        try { SetForegroundWindow(window); }
        finally { AttachThreadInput(caller, foreground, false); }
        return Foreground(window,pid);
    }
    public static bool TryFocusVerifiedWindow(IntPtr window, int pid) {
        if (!WindowVisible(window, pid)) return false;
        if (TryFocus(window, pid)) return true;
        uint owner;
        uint target = GetWindowThreadProcessId(window, out owner);
        if (target == 0 || owner != (uint)pid) return false;
        uint caller = GetCurrentThreadId();
        IntPtr front = GetForegroundWindow();
        uint foreground = front == IntPtr.Zero ? 0 : GetWindowThreadProcessId(front, out owner);
        bool attachedTarget = target != caller && AttachThreadInput(caller, target, true);
        if (target != caller && !attachedTarget) return false;
        bool attachedFront = false;
        try {
            if (foreground != 0 && foreground != caller && foreground != target) {
                attachedFront = AttachThreadInput(caller, foreground, true);
                if (!attachedFront) return false;
            }
            if (!WindowVisible(window, pid)) return false;
            BringWindowToTop(window);
            SetActiveWindow(window);
            SetForegroundWindow(window);
            return GameWindowActive(window, pid);
        } finally {
            if (attachedFront) AttachThreadInput(caller, foreground, false);
            if (attachedTarget) AttachThreadInput(caller, target, false);
        }
    }
    public static bool Keyboard(int key, bool down) {
        // The cursor cluster must use E0 scan codes, distinct from keypad keys.
        uint map;
        switch (key) {
            case 37: map = 0xE04B; break;
            case 38: map = 0xE048; break;
            case 39: map = 0xE04D; break;
            case 40: map = 0xE050; break;
            case 256: map = 0xE01C; break; // Keypad Enter
            default: map = MapVirtualKey((uint)key, 4); break;
        }
        if (map==0) return false;
        var input = new Input {type=1};
        input.value.key.scan=(ushort)(map & 0xff);
        input.value.key.flags=8u | (down ? 0u : 2u) | ((map & 0xff00)!=0 ? 1u : 0u);
        return Send(input);
    }
    public static bool Pointer(int dx, int dy, uint flags) {
        return Send(PointerInput(dx, dy, flags));
    }
    public static bool ClickClient(IntPtr window, int pid, int x, int y) {
        if (!PointerAtClientPosition(window, pid, x, y) || !GameWindowActive(window, pid)) return false;
        if (!Pointer(0, 0, 2)) return false;
        // Allow CEF to process the button press before releasing it.
        bool remainedActive = false;
        bool released;
        try {
            System.Threading.Thread.Sleep(35);
            remainedActive = GameWindowActive(window, pid);
        } finally {
            released = Pointer(0, 0, 4);
        }
        return remainedActive && released;
    }
    public static bool PointerInClient(IntPtr window, int pid, int dx, int dy) {
        Rect rect;
        Point cursor, origin = new Point();
        if (!GameWindowActive(window, pid) || !GetClientRect(window, out rect)
            || rect.Right <= 0 || rect.Bottom <= 0 || !ClientToScreen(window, ref origin)
            || !GetCursorPos(out cursor)) return false;
        int x = Math.Max(origin.X, Math.Min(origin.X + rect.Right - 1, cursor.X + dx));
        int y = Math.Max(origin.Y, Math.Min(origin.Y + rect.Bottom - 1, cursor.Y + dy));
        return (x == cursor.X && y == cursor.Y) || SetCursorPos(x, y);
    }
    public static bool PointerAtClientPosition(IntPtr window, int pid, int x, int y) {
        Rect rect;
        Point origin = new Point();
        if (x < 0 || x > 10000 || y < 0 || y > 10000 || !GameWindowActive(window, pid)
            || !GetClientRect(window, out rect) || rect.Right <= 0 || rect.Bottom <= 0
            || !ClientToScreen(window, ref origin)) return false;
        return SetCursorPos(origin.X + (int)((long)(rect.Right - 1) * x / 10000),
                            origin.Y + (int)((long)(rect.Bottom - 1) * y / 10000));
    }
    public static bool PointerAtDesktopPosition(int x, int y) {
        int width = GetSystemMetrics(0);
        int height = GetSystemMetrics(1);
        if (x < 0 || x > 10000 || y < 0 || y > 10000 || width <= 0 || height <= 0)
            return false;
        return SetCursorPos((int)((long)(width - 1) * x / 10000),
                            (int)((long)(height - 1) * y / 10000));
    }
    public static bool DesktopPointer(int dx, int dy) {
        if (Math.Abs((long)dx) > 2400 || Math.Abs((long)dy) > 2400) return false;
        return Pointer(dx, dy, 1); // MOUSEEVENTF_MOVE, raw relative delta
    }
    public static bool Wheel(int delta) {
        var input = PointerInput(0, 0, 0x0800);
        input.value.mouse.data = unchecked((uint)delta);
        return Send(input);
    }
    static Input PointerInput(int dx, int dy, uint flags) {
        var input = new Input();
        input.value.mouse.x=dx; input.value.mouse.y=dy; input.value.mouse.flags=flags;
        return input;
    }
    public static bool TimedPointer(int dx, int dy, uint flags, out long start, out long end) {
        var items = new[] {PointerInput(dx, dy, flags)};
        int size = Marshal.SizeOf(typeof(Input));
        start = Stopwatch.GetTimestamp();
        uint sent = SendInput(1, items, size);
        end = Stopwatch.GetTimestamp();
        return sent == 1;
    }
    static bool Send(Input input) { return SendInput(1,new[] {input},Marshal.SizeOf(typeof(Input)))==1; }
}
