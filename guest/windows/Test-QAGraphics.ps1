# Read-only adapter and device probe. Run in the interactive QA desktop.
param([switch]$TopologyOnly)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;

public static class CloudGamingGraphics {
    [DllImport("dxgi.dll")]
    static extern int CreateDXGIFactory1(ref Guid iid, out IntPtr factory);
    [DllImport("d3d11.dll")]
    static extern int D3D11CreateDevice(IntPtr adapter, uint type, IntPtr software, uint flags,
        IntPtr levels, uint levelCount, uint sdk, out IntPtr device, out uint featureLevel, out IntPtr context);
    [DllImport("d3d12.dll")]
    static extern int D3D12CreateDevice(IntPtr adapter, uint featureLevel, ref Guid iid, out IntPtr device);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int EnumObject(IntPtr self, uint index, out IntPtr result);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int GetDescription(IntPtr self, IntPtr result);

    static T Method<T>(IntPtr obj, int index) where T : class {
        var vtable = Marshal.ReadIntPtr(obj);
        return Marshal.GetDelegateForFunctionPointer(Marshal.ReadIntPtr(vtable, index * IntPtr.Size), typeof(T)) as T;
    }

    public class Output {
        public string Name { get; set; }
        public bool Attached { get; set; }
        public int Width { get; set; }
        public int Height { get; set; }
    }

    public class Adapter {
        public uint Index { get; set; }
        public string Name { get; set; }
        public int Vendor { get; set; }
        public string Luid { get; set; }
        public bool Software { get; set; }
        public string D3D11 { get; set; }
        public string D3D12 { get; set; }
        public string OutputEnumeration { get; set; }
        public List<Output> Outputs = new List<Output>();
    }

    const int NotFound = unchecked((int)0x887A0002);
    static string Hex(int code) { return String.Format("0x{0:X8}", code); }

    public static Adapter[] Probe(bool topologyOnly) {
        if (IntPtr.Size != 8) throw new NotSupportedException("64-bit Windows required");
        var factoryId = new Guid("770aae78-f26f-4dba-a829-253c83d1b387");
        var deviceId = new Guid("189819f1-1db6-4b57-be54-1821339b85f7");
        IntPtr factory;
        Marshal.ThrowExceptionForHR(CreateDXGIFactory1(ref factoryId, out factory));
        IntPtr desc = Marshal.AllocHGlobal(512);
        var adapters = new List<Adapter>();
        try {
            for (uint i = 0; i < 16; i++) {
                IntPtr adapter;
                int code = Method<EnumObject>(factory, 12)(factory, i, out adapter);
                if (code == NotFound) break;
                Marshal.ThrowExceptionForHR(code);
                try {
                    Marshal.ThrowExceptionForHR(Method<GetDescription>(adapter, 10)(adapter, desc));
                    var result = new Adapter { Index = i, Name = Marshal.PtrToStringUni(desc),
                        Vendor = Marshal.ReadInt32(desc, 256), Software = (Marshal.ReadInt32(desc, 304) & 2) != 0,
                        Luid = Hex(Marshal.ReadInt32(desc, 300)) + "_" + Hex(Marshal.ReadInt32(desc, 296)) };
                    if (!topologyOnly) {
                        IntPtr dev, ctx;
                        uint level;
                        result.D3D11 = Hex(D3D11CreateDevice(adapter, 0, IntPtr.Zero, 0, IntPtr.Zero, 0, 7, out dev, out level, out ctx));
                        if (ctx != IntPtr.Zero) Marshal.Release(ctx);
                        if (dev != IntPtr.Zero) Marshal.Release(dev);
                        result.D3D12 = Hex(D3D12CreateDevice(adapter, 0xb000, ref deviceId, out dev));
                        if (dev != IntPtr.Zero) Marshal.Release(dev);
                    }
                    for (uint j = 0; j < 16; j++) {
                        IntPtr output;
                        code = Method<EnumObject>(adapter, 7)(adapter, j, out output);
                        if (code < 0) { result.OutputEnumeration = Hex(code); break; }
                        try {
                            Marshal.ThrowExceptionForHR(Method<GetDescription>(output, 7)(output, desc));
                            result.Outputs.Add(new Output { Name = Marshal.PtrToStringUni(desc),
                                Attached = Marshal.ReadInt32(desc, 80) != 0,
                                Width = Marshal.ReadInt32(desc, 72) - Marshal.ReadInt32(desc, 64),
                                Height = Marshal.ReadInt32(desc, 76) - Marshal.ReadInt32(desc, 68) });
                        } finally { Marshal.Release(output); }
                    }
                    adapters.Add(result);
                } finally { Marshal.Release(adapter); }
            }
            return adapters.ToArray();
        } finally {
            Marshal.FreeHGlobal(desc);
            Marshal.Release(factory);
        }
    }
}
'@
[CloudGamingGraphics]::Probe($TopologyOnly.IsPresent) | ConvertTo-Json -Depth 5 -Compress |
    Set-Content -LiteralPath (Join-Path $env:TEMP 'cloudgaming-qa-graphics.json') -Encoding UTF8
