# Display probe for the dedicated interactive Sunshine QA console.
param(
    [ValidatePattern('^DISPLAY[0-9]{1,3}$')][string]$DisplayName,
    [switch]$ActivateMtt,
    [switch]$MttPrimary
)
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
  [FieldOffset(72)] public int fields;
  [FieldOffset(76)] public int x;
  [FieldOffset(80)] public int y;
  [FieldOffset(168)] public int depth;
  [FieldOffset(172)] public int width;
  [FieldOffset(176)] public int height;
  [FieldOffset(180)] public int flags;
  [FieldOffset(184)] public int hz;
 }
 [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern bool EnumDisplaySettings(string name,int number,ref Mode mode);
 [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int ChangeDisplaySettingsEx(string name,ref Mode mode,IntPtr window,int flags,IntPtr param);

 [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
 public struct Device {
   public int size;
   [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string name;
   [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string description;
   public int flags;
   [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string id;
   [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string key;
 }
 [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern bool EnumDisplayDevices(string name,int index,ref Device device,int flags);
 [DllImport("user32.dll", CharSet=CharSet.Unicode, EntryPoint="ChangeDisplaySettingsExW")]
 static extern int ApplyAll(string name,IntPtr mode,IntPtr window,int flags,IntPtr param);
 public static string FindMttDisplay() {
   var matches=new List<string>();
   for(int i=0;i<32;i++) {
     var adapter=new Device{size=Marshal.SizeOf(typeof(Device))};
     if (!EnumDisplayDevices(null,i,ref adapter,0)) break;
     var monitor=new Device{size=Marshal.SizeOf(typeof(Device))};
     if (EnumDisplayDevices(adapter.name,0,ref monitor,0) && !String.IsNullOrEmpty(monitor.id) &&
         monitor.id.IndexOf("MTT1337",StringComparison.OrdinalIgnoreCase)>=0)
       matches.Add(adapter.name);
   }
   if(matches.Count!=1) throw new InvalidOperationException("Expected a single MttVDD device in GDI.");
   return matches[0];
 }
 public static void Attach(string name,Mode mode) {
   mode.fields=0x005C0020; mode.x=1920;mode.y=0;
   int result=ChangeDisplaySettingsEx(name,ref mode,IntPtr.Zero,0x10000001,IntPtr.Zero);
   if(result!=0) throw new InvalidOperationException("Attach staging: "+result);
   result=ApplyAll(null,IntPtr.Zero,IntPtr.Zero,0,IntPtr.Zero);
   if(result!=0) throw new InvalidOperationException("Attach application: "+result);
 }
 public static void SelectPrimary(string name, string previous, Mode mode) {
   var originalPrimary = Current(previous);
   var originalAlternate = Current(name);
   var old = originalPrimary;
   old.fields=0x20; old.x=-old.width; old.y=0;
   mode.fields=0x005C0020; mode.x=0;mode.y=0;
   try {
     int result=ChangeDisplaySettingsEx(previous,ref old,IntPtr.Zero,0x10000001,IntPtr.Zero);
     if(result!=0) throw new InvalidOperationException("Stage previous primary: "+result);
     result=ChangeDisplaySettingsEx(name,ref mode,IntPtr.Zero,0x10000011,IntPtr.Zero);
     if(result!=0) throw new InvalidOperationException("Stage MttVDD primary: "+result);
     result=ApplyAll(null,IntPtr.Zero,IntPtr.Zero,0,IntPtr.Zero);
     if(result!=0) throw new InvalidOperationException("Apply MttVDD primary: "+result);
   } catch {
     originalPrimary.fields=originalAlternate.fields=0x005C0020;
     ChangeDisplaySettingsEx(previous,ref originalPrimary,IntPtr.Zero,0x10000011,IntPtr.Zero);
     ChangeDisplaySettingsEx(name,ref originalAlternate,IntPtr.Zero,0x10000001,IntPtr.Zero);
     ApplyAll(null,IntPtr.Zero,IntPtr.Zero,0,IntPtr.Zero);
     throw;
   }
 }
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
 public static void Apply(string name,Mode mode) {
  mode.fields=0x005C0000;
  int test=ChangeDisplaySettingsEx(name,ref mode,IntPtr.Zero,2,IntPtr.Zero);
  if (test!=0) throw new InvalidOperationException("CDS_TEST: "+test);
  int apply=ChangeDisplaySettingsEx(name,ref mode,IntPtr.Zero,0,IntPtr.Zero);
  if (apply!=0) throw new InvalidOperationException("Temporary mode: "+apply);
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
if ($ActivateMtt) {
    if ($DisplayName) { throw 'Choose activation or an explicit display name.' }
    $stage = 'C:\ProgramData\CloudGamingV2-Pattern\VerifyMttVddQA\retain-for-reboot'
    if (!(Test-Path -LiteralPath $stage)) { throw 'Missing temporary QA driver stage.' }
    $name = [QaDisplay]::FindMttDisplay()
    $target = @([QaDisplay]::Supported($name) | Where-Object hz -eq 120)
    if (!$target.Count) { throw 'MttVDD does not expose 1080p120.' }
    if ($name -notin @([Windows.Forms.Screen]::AllScreens.DeviceName)) {
        [QaDisplay]::Attach($name,$target[0])
        Start-Sleep -Seconds 2
    }
    $primary = [Windows.Forms.Screen]::PrimaryScreen.DeviceName
    if ($MttPrimary -and $primary -ne $name) {
        if ([Windows.Forms.Screen]::AllScreens.Count -ne 2) { throw 'Unexpected QA display topology.' }
        [QaDisplay]::SelectPrimary($name,$primary,$target[0])
        Start-Sleep -Seconds 2
        if ([Windows.Forms.Screen]::PrimaryScreen.DeviceName -ne $name) { throw 'MttVDD did not become primary.' }
    } else {
        [QaDisplay]::Apply($name,$target[0])
    }
} else {
    $screens = @([Windows.Forms.Screen]::AllScreens)
    if ($DisplayName) {
        $screens = @($screens | Where-Object { $_.DeviceName.EndsWith('\' + $DisplayName) })
    }
    if ($screens.Count -ne 1) {
        throw ('Expected only the isolated QA output. Active outputs: ' + ($screens.DeviceName -join ', '))
    }
    $name = $screens[0].DeviceName
}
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
