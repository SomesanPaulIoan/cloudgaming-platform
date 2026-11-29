using System;
using System.Diagnostics;
using System.Runtime.InteropServices;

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
    [DllImport("user32.dll")] static extern bool AttachThreadInput(uint attach, uint target, bool enabled);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    public static bool Foreground(IntPtr window, int pid) {
        uint owner;
        return window != IntPtr.Zero && GetForegroundWindow() == window &&
            GetWindowThreadProcessId(window, out owner) != 0 && owner == (uint)pid;
    }
    public static bool GameWindowActive(IntPtr window, int pid) {
        return Foreground(window, pid) && IsWindowVisible(window) && !IsIconic(window);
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
    public static bool Keyboard(int key, bool down) {
        uint map=MapVirtualKey((uint)key,4);
        if (map==0) return false;
        var input = new Input {type=1};
        input.value.key.scan=(ushort)(map & 0xff);
        input.value.key.flags=8u | (down ? 0u : 2u) | ((map & 0xff00)!=0 ? 1u : 0u);
        return Send(input);
    }
    public static bool Pointer(int dx, int dy, uint flags) {
        return Send(PointerInput(dx, dy, flags));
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
