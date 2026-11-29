# Read-only probe for the dedicated interactive Sunshine QA console.
param([ValidatePattern('^DISPLAY[0-9]{1,3}$')][string]$DisplayName)
$ErrorActionPreference = 'Stop'
if ($env:USERNAME -ne 'pcgqa' -or (Get-Process -Id $PID).SessionId -eq 0) { throw 'QA console only' }
$receipt = Join-Path $env:TEMP 'pcg-refresh-probe.json'
trap {
    @{error=$_.Exception.Message} | ConvertTo-Json -Compress | Set-Content -LiteralPath $receipt -Encoding Ascii
    exit 1
}
Add-Type -AssemblyName System.Windows.Forms
Add-Type @'
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Collections.Generic;
public static class QaDisplay {
 [StructLayout(LayoutKind.Explicit, Size=220, CharSet=CharSet.Unicode)]
 public struct Mode {
  [FieldOffset(68)] public short size;
  [FieldOffset(168)] public int depth;
  [FieldOffset(172)] public int width;
  [FieldOffset(176)] public int height;
  [FieldOffset(184)] public int hz;
 }
 [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern bool EnumDisplaySettings(string name,int number,ref Mode mode);
 [DllImport("dxgi.dll")] static extern int CreateDXGIFactory1(ref Guid iid,out IntPtr obj);
 [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int EnumObject(IntPtr self,uint index,out IntPtr obj);
 [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int GetDesc(IntPtr self,IntPtr desc);
 [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int Wait(IntPtr self);
 static T Method<T>(IntPtr obj,int index) where T:class {
  IntPtr table=Marshal.ReadIntPtr(obj);
  return Marshal.GetDelegateForFunctionPointer(Marshal.ReadIntPtr(table,index*IntPtr.Size),typeof(T)) as T;
 }
 public static Mode Current(string name) {
  var mode=new Mode {size=220};
  if (!EnumDisplaySettings(name,-1,ref mode)) throw new InvalidOperationException("Current display mode unavailable");
  return mode;
 }
 public static Mode[] Supported(string name) {
  var result=new List<Mode>();
  for (int i=0;i<1024;i++) {
   var mode=new Mode {size=220};
   if (!EnumDisplaySettings(name,i,ref mode)) break;
   if (mode.width==1920 && mode.height==1080 && mode.depth==32) result.Add(mode);
  }
  return result.ToArray();
 }
 public static double ScanRate(string name) {
  var iid=new Guid("770aae78-f26f-4dba-a829-253c83d1b387");
  IntPtr factory;
  Marshal.ThrowExceptionForHR(CreateDXGIFactory1(ref iid,out factory));
  IntPtr desc=Marshal.AllocHGlobal(128);
  try {
   IntPtr adapter;
   for (uint i=0;Method<EnumObject>(factory,7)(factory,i,out adapter)==0;i++) {
    try {
     IntPtr output;
     for (uint j=0;Method<EnumObject>(adapter,7)(adapter,j,out output)==0;j++) {
      try {
       Marshal.ThrowExceptionForHR(Method<GetDesc>(output,7)(output,desc));
       if (!String.Equals(name,Marshal.PtrToStringUni(desc),StringComparison.OrdinalIgnoreCase)) continue;
       var wait=Method<Wait>(output,10);
       Marshal.ThrowExceptionForHR(wait(output));
       var timer=Stopwatch.StartNew();
       for (int n=0;n<48;n++) Marshal.ThrowExceptionForHR(wait(output));
       return 48/timer.Elapsed.TotalSeconds;
      } finally { Marshal.Release(output); }
     }
    } finally { Marshal.Release(adapter); }
   }
   throw new InvalidOperationException("QA DXGI output unavailable");
  } finally { Marshal.FreeHGlobal(desc); Marshal.Release(factory); }
 }
}
'@
$screens = @([Windows.Forms.Screen]::AllScreens)
if ($DisplayName) {
    $screens = @($screens | Where-Object { $_.DeviceName.EndsWith('\' + $DisplayName) })
}
if ($screens.Count -ne 1) {
    throw ('Expected only the isolated QA output. Active outputs: ' + ($screens.DeviceName -join ', '))
}
$name = $screens[0].DeviceName
$current = [QaDisplay]::Current($name)
$supported = @([QaDisplay]::Supported($name))
$rates = @($supported | ForEach-Object hz | Sort-Object -Unique)
$result = @{
    display = $name
    mode = "$($current.width)x$($current.height)"
    current_hz = $current.hz
    dxgi_vblank_hz = [Math]::Round([QaDisplay]::ScanRate($name),2)
    supported_1080p_hz = $rates
}
$result | ConvertTo-Json -Compress | Set-Content -LiteralPath $receipt -Encoding Ascii
