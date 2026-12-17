#!/usr/bin/env python3
"""Provision and qualify the signed VDD 26.12.3 display on one Windows canary."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree
import json
import sys

from windows_save_qga import WindowsSaveQga, powershell, ready_agent


ZIP_SHA256 = "9238068c6288e05445381e7bfb111d71e1a554d44f5f9293d5156d181c83c066"
FILES = {
    "MttVDD.cat": "ee3501e3120210e16cf198b57cac55b23f4ad41a58f597199d99c47d6a5f5ac8",
    "MttVDD.dll": "b0e39e6ea01171f1dca7b047d09100400f40883ce6a4fe1b37eb80ac095d7828",
    "MttVDD.inf": "2cb2bbf71a3174bc37e5e12be245eb8b767b6b3aac0ab2b36da55ccc61f943b9",
    "vdd_settings.xml": "f2d9d56cb62ab7f406b47b0c351aebe8b22486e7567953d591f69d439e03a535",
}
ROOT = r"C:\VirtualDisplayDriver"
DEVICE_NAME = "CloudGaming VDD 26.12.3"
DEVICE_HARDWARE_ID = r"Root\MttVDD"
MODE_RESULT = r"C:\ProgramData\CloudGamingV2\VddMode\result.txt"
DISPLAYCONFIG_FILES = {
    "DisplayConfig.deps.json": "4ab055a63b9ac0845ff502302bbcec7edf072368119b5a2210e0a11b86067017",
    "DisplayConfig.dll": "081fd8967ef5b37a5b011a0e7f96b00c1d4e50e3d5e31730366bd161ccfb99f3",
    "DisplayConfig.psd1": "eccaaf77fef551fee10f3f725e364d9004220ac84d9baae998e1314e05163b26",
    "DisplayConfigFormat.ps1xml": "9abe0076533da9838df88bb81ba38da199c3109e5f155b1dd10d3f421b29bb44",
    "DisplayConfigType.ps1xml": "522f68acda528bec58fc22838698d171a7c62746e7b0a630293815a826d50944",
    "LICENSE": "14c4dd5d2bbb1a579d175fec980f060644425751ac76cc9328ca902527d1a3e3",
}


def run(agent, code, timeout=90):
    with ready_agent(agent, timeout=30) as send:
        return powershell(send, [
            "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
            "-Command", "$ErrorActionPreference='Stop';" + code,
        ], timeout=timeout)


def inspect(agent):
    return run(agent, r"""
[ordered]@{
  os=(Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,BuildNumber)
  displays=@(Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion,
    CurrentHorizontalResolution,CurrentVerticalResolution,CurrentRefreshRate,Status,PNPDeviceID)
  vdd=@(Get-PnpDevice -Class Display -ErrorAction SilentlyContinue |
    Where-Object { $_.FriendlyName -match 'VDD|Virtual Display' -or
      $_.InstanceId -like 'ROOT\DISPLAY\*' } |
    Select-Object FriendlyName,InstanceId,Status,Problem)
  iddcx=(Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers' `
    -ErrorAction SilentlyContinue).IddCxVersion
} | ConvertTo-Json -Depth 5
""")


def create_device(agent):
    """Create the root-enumerated VDD device after the customer profile is active."""
    return run(agent, rf"""
Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
public static class CloudGamingVddDevice {{
  [StructLayout(LayoutKind.Sequential)]
  public struct SP_DEVINFO_DATA {{
    public uint cbSize; public Guid ClassGuid; public uint DevInst; public UIntPtr Reserved;
  }}
  [DllImport("setupapi.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  static extern IntPtr SetupDiCreateDeviceInfoList(ref Guid ClassGuid, IntPtr hwndParent);
  [DllImport("setupapi.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  static extern bool SetupDiCreateDeviceInfo(IntPtr set, string name, ref Guid cls,
    string description, IntPtr parent, uint flags, ref SP_DEVINFO_DATA data);
  [DllImport("setupapi.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  static extern bool SetupDiSetDeviceRegistryProperty(IntPtr set, ref SP_DEVINFO_DATA data,
    uint property, byte[] buffer, uint size);
  [DllImport("setupapi.dll", SetLastError=true)]
  static extern bool SetupDiCallClassInstaller(uint function, IntPtr set,
    ref SP_DEVINFO_DATA data);
  [DllImport("setupapi.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  static extern bool SetupDiGetDeviceInstanceId(IntPtr set, ref SP_DEVINFO_DATA data,
    StringBuilder id, uint size, out uint required);
  [DllImport("setupapi.dll", SetLastError=true)]
  static extern bool SetupDiDestroyDeviceInfoList(IntPtr set);
  [DllImport("newdev.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  static extern bool UpdateDriverForPlugAndPlayDevices(IntPtr parent, string hardwareId,
    string inf, uint flags, out bool reboot);
  public static string Create(string inf) {{
    Guid display=new Guid("4D36E968-E325-11CE-BFC1-08002BE10318");
    IntPtr set=SetupDiCreateDeviceInfoList(ref display,IntPtr.Zero);
    if(set==new IntPtr(-1)) throw new Win32Exception(Marshal.GetLastWin32Error());
    SP_DEVINFO_DATA data=new SP_DEVINFO_DATA();
    data.cbSize=(uint)Marshal.SizeOf(data);
    try {{
      if(!SetupDiCreateDeviceInfo(set,"{DEVICE_NAME}",ref display,
          "{DEVICE_NAME}",IntPtr.Zero,1,ref data))
        throw new Win32Exception(Marshal.GetLastWin32Error());
      byte[] ids=Encoding.Unicode.GetBytes("Root\\MttVDD\0\0");
      if(!SetupDiSetDeviceRegistryProperty(set,ref data,1,ids,(uint)ids.Length))
        throw new Win32Exception(Marshal.GetLastWin32Error());
      if(!SetupDiCallClassInstaller(0x19,set,ref data))
        throw new Win32Exception(Marshal.GetLastWin32Error());
      uint needed;
      SetupDiGetDeviceInstanceId(set,ref data,null,0,out needed);
      StringBuilder id=new StringBuilder((int)needed);
      if(!SetupDiGetDeviceInstanceId(set,ref data,id,(uint)id.Capacity,out needed))
        throw new Win32Exception(Marshal.GetLastWin32Error());
      bool reboot;
      if(!UpdateDriverForPlugAndPlayDevices(IntPtr.Zero,@"Root\MttVDD",inf,3,out reboot))
        throw new Win32Exception(Marshal.GetLastWin32Error());
      return id.ToString()+(reboot?":REBOOT":"");
    }} finally {{ SetupDiDestroyDeviceInfoList(set); }}
  }}
}}
'@
$existing=Get-PnpDevice -Class Display -ErrorAction SilentlyContinue |
    Where-Object {{ $_.InstanceId -like 'ROOT\MttVDD\*' -or
      $_.InstanceId -like 'ROOT\CLOUDGAMING_VDD_26.12.3\*' -or
      $_.FriendlyName -in @('Virtual Display Driver','{DEVICE_NAME}') }}
if ($existing) {{
    $target=$existing[0].InstanceId
    $created='VDD_DEVICE_PRESENT:' + $target
}} else {{
    $created=[CloudGamingVddDevice]::Create((Join-Path '{ROOT}' 'MttVDD.inf'))
    $target=$created -replace ':REBOOT$',''
    $created='VDD_DEVICE_CREATED:' + $target
}}
for ($attempt=0; $attempt -lt 120; ++$attempt) {{
    $device=Get-PnpDevice -InstanceId $target -ErrorAction SilentlyContinue
    if ($device.Status -eq 'OK' -and $device.Problem -eq 0) {{
        $created
        return
    }}
    Start-Sleep -Milliseconds 250
}}
throw "VDD device $target did not initialize: status=$($device.Status) problem=$($device.Problem)"
""", timeout=180)


def force_native_settings(settings, width=2560, height=1440):
    """Make the canary IDD expose one deterministic native mode."""
    if (width, height) not in ((1920, 1080), (2560, 1440)):
        raise RuntimeError("Unsupported VDD mode")
    root = ElementTree.fromstring(settings)
    global_modes = root.find("global")
    resolutions = root.find("resolutions")
    preferred = root.find("./auto_resolutions/preferred_mode")
    if global_modes is None or resolutions is None or preferred is None:
        raise RuntimeError("VDD settings are incomplete")
    for node in list(global_modes.findall("g_refresh_rate")):
        global_modes.remove(node)
    ElementTree.SubElement(global_modes, "g_refresh_rate").text = "60"
    resolutions.clear()
    resolution = ElementTree.SubElement(resolutions, "resolution")
    for name, value in (("width", str(width)), ("height", str(height)),
                        ("refresh_rate", "60")):
        ElementTree.SubElement(resolution, name).text = value
    for name, value in (("fallback_width", str(width)), ("fallback_height", str(height)),
                        ("fallback_refresh", "60")):
        node = preferred.find(name)
        if node is None:
            node = ElementTree.SubElement(preferred, name)
        node.text = value
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


def force_native_1440p_settings(settings):
    """Backward-compatible helper for the historical 1440p VDD profile."""
    return force_native_settings(settings, 2560, 1440)


def stage_displayconfig(agent):
    source = (Path(__file__).resolve().parents[1] / "guest" / "windows" /
              "assets" / "displayconfig-3.0.2")
    payload = {}
    for name, expected in DISPLAYCONFIG_FILES.items():
        content = (source / name).read_bytes()
        if sha256(content).hexdigest() != expected:
            raise RuntimeError(f"DisplayConfig asset digest mismatch for {name}")
        payload[name] = content
    target = Path(r"C:\ProgramData\CloudGamingV2\DisplayConfig")
    run(agent, rf"""
$root='{target}'
$null=[IO.Directory]::CreateDirectory($root)
if (!(Test-Path -LiteralPath $root -PathType Container)) {{
    throw 'Could not create the DisplayConfig staging directory'
}}
'DISPLAYCONFIG_DIRECTORY_READY'
""", timeout=30)
    with ready_agent(agent, timeout=30) as send:
        for name, content in payload.items():
            WindowsSaveQga._write(send, target / name, content)
        return powershell(send, [
            "-NoProfile", "-NonInteractive", "-Command",
            rf"""
$root='{target}'
Get-ChildItem -LiteralPath $root -File | Unblock-File
& icacls.exe $root /grant '*S-1-5-32-545:(OI)(CI)RX' /T | Out-Null
if ($LASTEXITCODE -ne 0) {{ throw 'Could not grant DisplayConfig module access' }}
'DISPLAYCONFIG_READY'
"""], timeout=45)


def install(agent, archive, width=2560, height=1440):
    raw = archive.read_bytes()
    if sha256(raw).hexdigest() != ZIP_SHA256:
        raise RuntimeError("VDD release archive digest mismatch")
    with ZipFile(archive) as package:
        contents = {}
        for name, expected in FILES.items():
            content = package.read(name)
            if sha256(content).hexdigest() != expected:
                raise RuntimeError(f"VDD package digest mismatch for {name}")
            contents[name] = content
        try:
            settings = contents["vdd_settings.xml"]
            contents["vdd_settings.xml"] = settings.replace(
                b"<D3D12SwapChain>true</D3D12SwapChain>",
                b"<D3D12SwapChain>false</D3D12SwapChain>",
            )
            contents["vdd_settings.xml"] = force_native_settings(
                contents["vdd_settings.xml"], width, height)
        except KeyError:
            raise RuntimeError("VDD settings are missing") from None

    run(agent, rf"""
$root='{ROOT}'
if (Test-Path -LiteralPath $root) {{
    $item=Get-Item -LiteralPath $root -Force
    if (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {{
        throw 'Unexpected VDD staging path'
    }}
}} else {{
    $null=[IO.Directory]::CreateDirectory($root)
}}
""")
    with ready_agent(agent, timeout=30) as send:
        for name, content in contents.items():
            WindowsSaveQga._write(send, ROOT + "\\" + name, content)

    receipt = run(agent, rf"""
$root='{ROOT}'
foreach ($name in @('MttVDD.cat','MttVDD.dll','MttVDD.inf','vdd_settings.xml')) {{
    if (!(Test-Path -LiteralPath (Join-Path $root $name) -PathType Leaf)) {{
        throw "Missing VDD artifact $name"
    }}
}}
$cat=Get-AuthenticodeSignature -LiteralPath (Join-Path $root 'MttVDD.cat')
$dll=Get-AuthenticodeSignature -LiteralPath (Join-Path $root 'MttVDD.dll')
if ($cat.Status -ne 'Valid' -or $dll.Status -ne 'Valid') {{
    throw "VDD Authenticode failure: cat=$($cat.Status) dll=$($dll.Status)"
}}
if ($cat.SignerCertificate.Subject -notmatch 'SignPath Foundation' -or
    $dll.SignerCertificate.Subject -notmatch 'SignPath Foundation') {{
    throw 'Unexpected VDD signer'
}}
$publisher=Join-Path $env:ProgramData ('vdd-publisher-' + [Guid]::NewGuid().ToString('N') + '.cer')
try {{
    [IO.File]::WriteAllBytes($publisher, $cat.SignerCertificate.Export('Cert'))
    & certutil.exe -addstore -f TrustedPublisher $publisher | Out-Null
    if ($LASTEXITCODE -ne 0) {{ throw 'Could not trust the verified VDD publisher certificate' }}
}} finally {{
    if ([IO.File]::Exists($publisher)) {{ [IO.File]::Delete($publisher) }}
}}
$output=& pnputil.exe /add-driver (Join-Path $root 'MttVDD.inf') /install 2>&1
$exit=$LASTEXITCODE
if ($exit -notin @(0, 259)) {{
    throw "pnputil failed ($exit): $($output -join ' ')"
}}
'VDD_DRIVER_PACKAGE_ADDED'
""", timeout=120)
    if receipt != "VDD_DRIVER_PACKAGE_ADDED":
        raise RuntimeError(receipt)

    created = create_device(agent)
    return {"install": receipt, "device": created, "inspect": inspect(agent)}


def remove_device(agent):
    """Remove only the VDD device instance; retain the signed driver package."""
    return run(agent, r"""
$devices=@(Get-PnpDevice -Class Display -ErrorAction SilentlyContinue |
    Where-Object { $_.InstanceId -like 'ROOT\MttVDD\*' -or
      $_.InstanceId -like 'ROOT\CLOUDGAMING_VDD_26.12.3\*' -or
      $_.FriendlyName -in @('Virtual Display Driver','CloudGaming VDD 26.12.3') })
foreach ($device in $devices) {
    & pnputil.exe /remove-device $device.InstanceId | Out-Null
    if ($LASTEXITCODE -notin @(0, 3010)) {
        & pnputil.exe /remove-device $device.InstanceId /force | Out-Null
        if ($LASTEXITCODE -notin @(0, 3010)) {
            throw "Could not remove $($device.InstanceId): $LASTEXITCODE"
        }
    }
}
for ($attempt = 0; $attempt -lt 40; ++$attempt) {
    $remaining=@(Get-PnpDevice -Class Display -ErrorAction SilentlyContinue |
        Where-Object { $_.InstanceId -like 'ROOT\MttVDD\*' -or
          $_.InstanceId -like 'ROOT\CLOUDGAMING_VDD_26.12.3\*' -or
          $_.FriendlyName -in @('Virtual Display Driver','CloudGaming VDD 26.12.3') })
    if ($remaining.Count -eq 0) { 'VDD_DEVICE_ABSENT'; return }
    Start-Sleep -Milliseconds 250
}
throw 'The VDD device instance is still present'
""", timeout=60)


def remove(agent):
    return run(agent, r"""
$devices=@(Get-PnpDevice -Class Display -PresentOnly -ErrorAction SilentlyContinue |
    Where-Object { $_.InstanceId -like 'ROOT\MttVDD\*' -or
      $_.FriendlyName -eq 'CloudGaming VDD 26.12.3' })
foreach ($device in $devices) {
    & pnputil.exe /remove-device $device.InstanceId | Out-Null
    if ($LASTEXITCODE -notin @(0, 3010)) {
        throw "Could not remove $($device.InstanceId): $LASTEXITCODE"
    }
}
$packages=& pnputil.exe /enum-drivers
$text=$packages -join "`n"
if ($text -match 'MttVDD\.inf') {
    $published=[regex]::Matches($text,'(?ms)Published Name:\s*(\S+\.inf).*?Original Name:\s*MttVDD\.inf') |
        ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique
    foreach ($name in $published) {
        & pnputil.exe /delete-driver $name /uninstall /force | Out-Null
        if ($LASTEXITCODE -notin @(0, 3010)) {
            throw "Could not delete VDD driver package ${name}: $LASTEXITCODE"
        }
    }
}
if ($devices.Count) { 'VDD_REMOVED' } else { 'VDD_ALREADY_ABSENT' }
""", timeout=180)


def disable_titan(agent):
    """Keep Titan installed but inactive while the reviewed VDD is selected."""
    return run(agent, r"""
$titan = @(Get-PnpDevice -Class Display -PresentOnly -ErrorAction SilentlyContinue |
    Where-Object { $_.FriendlyName -eq 'Titan Virtual Display Studio' -and $_.Status -eq 'OK' })
foreach ($device in $titan) {
    & pnputil.exe /disable-device $device.InstanceId | Out-Null
    if ($LASTEXITCODE -notin @(0, 3010)) {
        throw "Could not disable Titan fallback $($device.InstanceId): $LASTEXITCODE"
    }
}
'TITAN_DISABLED'
""", timeout=60)


def remove_active_titan(agent):
    """Remove only the active Titan device; its signed package remains installed."""
    return run(agent, r"""
$titan = @(Get-PnpDevice -Class Display -PresentOnly -ErrorAction SilentlyContinue |
    Where-Object { $_.FriendlyName -eq 'Titan Virtual Display Studio' })
$task = Get-ScheduledTask -TaskPath '\CloudGamingV2\' -TaskName 'PersistentVirtualDisplay' `
    -ErrorAction SilentlyContinue
if ($task) {
    if ($task.State -eq 'Running') {
        Stop-ScheduledTask -InputObject $task
    }
    Disable-ScheduledTask -InputObject $task | Out-Null
}
foreach ($device in $titan) {
    & pnputil.exe /remove-device $device.InstanceId /force | Out-Null
    if ($LASTEXITCODE -notin @(0, 3010)) {
        throw "Could not remove active Titan $($device.InstanceId): $LASTEXITCODE"
    }
}
'TITAN_DEVICE_REMOVED'
""", timeout=90)


def set_vdd_enabled(agent, enabled):
    action = "/enable-device" if enabled else "/disable-device"
    expected = "VDD_ENABLED" if enabled else "VDD_DISABLED"
    return run(agent, rf"""
$devices = @(Get-PnpDevice -Class Display -PresentOnly -ErrorAction SilentlyContinue |
    Where-Object {{ $_.InstanceId -like 'ROOT\CLOUDGAMING_VDD_26.12.3\*' }})
if ($devices.Count -ne 1) {{
    throw "Expected one VDD device, found $($devices.Count)"
}}
$already = if ({"$true" if enabled else "$false"}) {{
    $devices[0].Status -eq 'OK' -and $devices[0].Problem -eq 'CM_PROB_NONE'
}} else {{
    $devices[0].Status -ne 'OK' -or $devices[0].Problem -ne 'CM_PROB_NONE'
}}
if ($already) {{ '{expected}'; return }}
& pnputil.exe '{action}' $devices[0].InstanceId | Out-Null
if ($LASTEXITCODE -notin @(0, 3010)) {{
    throw "VDD state change failed: $LASTEXITCODE"
}}
for ($attempt = 0; $attempt -lt 60; ++$attempt) {{
    $device = Get-PnpDevice -InstanceId $devices[0].InstanceId -ErrorAction SilentlyContinue
    $ok = if ({"$true" if enabled else "$false"}) {{
        $device.Status -eq 'OK' -and $device.Problem -eq 'CM_PROB_NONE'
    }} else {{
        $device.Status -ne 'OK' -or $device.Problem -ne 'CM_PROB_NONE'
    }}
    if ($ok) {{ '{expected}'; return }}
    Start-Sleep -Milliseconds 250
}}
throw 'VDD did not reach the requested PnP state'
""", timeout=60)


def set_mode(agent, width, height, *, primary=True):
    script = rf"""
$ErrorActionPreference = 'Stop'
$displayConfig = 'C:\ProgramData\CloudGamingV2\DisplayConfig\DisplayConfig.psd1'
if (Test-Path -LiteralPath $displayConfig -PathType Leaf) {{
    Import-Module $displayConfig -Force
    $vdd = @(Get-DisplayInfo | Where-Object {{
        $_.DisplayName -match 'VDD by MTT|Virtual Display Driver|CloudGaming VDD'
    }}) | Select-Object -First 1
    if ($vdd) {{
        Set-DisplayResolution -DisplayId $vdd.DisplayId -Width {width} -Height {height} -AllowChanges
        if ({'$true' if primary else '$false'}) {{
            Set-DisplayPrimary -DisplayId $vdd.DisplayId
        }}
        Start-Sleep -Milliseconds 250
        $applied = Get-DisplayInfo -DisplayId $vdd.DisplayId
        if ($applied.Active -and
                $applied.Mode.Width -eq {width} -and $applied.Mode.Height -eq {height} -and
                $applied.Mode.RefreshRate -eq 60 -and
                ({'$true' if primary else '$false'}) -eq [bool]$applied.Primary) {{
            'DISPLAY_MODE:' + $vdd.DisplayId + ':0:0' | Set-Content -LiteralPath '{MODE_RESULT}' -Encoding UTF8
            return
        }}
    }}
}}
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class CloudGamingDisplayMode {{
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Ansi)]
  public struct DISPLAY_DEVICE {{
    public int cb;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string DeviceName;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string DeviceString;
    public int StateFlags;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string DeviceID;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string DeviceKey;
  }}
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Ansi)]
  public struct DEVMODE {{
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string dmDeviceName;
    public ushort dmSpecVersion, dmDriverVersion, dmSize, dmDriverExtra;
    public uint dmFields;
    public int dmPositionX, dmPositionY;
    public uint dmDisplayOrientation, dmDisplayFixedOutput;
    public short dmColor, dmDuplex, dmYResolution, dmTTOption, dmCollate;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string dmFormName;
    public ushort dmLogPixels;
    public uint dmBitsPerPel, dmPelsWidth, dmPelsHeight, dmDisplayFlags,
      dmDisplayFrequency;
    public uint dmICMMethod, dmICMIntent, dmMediaType, dmDitherType,
      dmReserved1, dmReserved2, dmPanningWidth, dmPanningHeight;
  }}
  [DllImport("user32.dll", CharSet=CharSet.Ansi)]
  static extern bool EnumDisplayDevicesA(string device, uint number,
    ref DISPLAY_DEVICE info, uint flags);
  [DllImport("user32.dll", CharSet=CharSet.Ansi)]
  static extern bool EnumDisplaySettingsA(string device, int mode,
    ref DEVMODE settings);
  [DllImport("user32.dll", CharSet=CharSet.Ansi)]
  static extern int ChangeDisplaySettingsExA(string device, ref DEVMODE mode,
    IntPtr hwnd, uint flags, IntPtr parameters);
  public static string Apply(int width, int height) {{
    for (uint i=0;;i++) {{
      DISPLAY_DEVICE display=new DISPLAY_DEVICE(); display.cb=Marshal.SizeOf(display);
      if(!EnumDisplayDevicesA(null,i,ref display,0)) break;
      if((display.StateFlags&1)==0 || (
          display.DeviceString.IndexOf("Virtual Display Driver",StringComparison.OrdinalIgnoreCase)<0 &&
          display.DeviceString.IndexOf("CloudGaming VDD",StringComparison.OrdinalIgnoreCase)<0)) continue;
      var available=new System.Collections.Generic.List<string>();
      for (int index=0; index<4096; index++) {{
        DEVMODE mode=new DEVMODE(); mode.dmSize=(ushort)Marshal.SizeOf(mode);
        if(!EnumDisplaySettingsA(display.DeviceName,index,ref mode)) break;
        available.Add(mode.dmPelsWidth+"x"+mode.dmPelsHeight+"@"+mode.dmDisplayFrequency);
        if(mode.dmPelsWidth!=(uint)width || mode.dmPelsHeight!=(uint)height ||
            mode.dmDisplayFrequency!=60) continue;
        mode.dmFields=0x00040000|0x00080000|0x00100000|0x00400000;
        int test=ChangeDisplaySettingsExA(display.DeviceName,ref mode,IntPtr.Zero,0x00000002,IntPtr.Zero);
        if(test!=0) return display.DeviceName+":"+test+":test";
        int applied=ChangeDisplaySettingsExA(display.DeviceName,ref mode,IntPtr.Zero,
          __FLAGS__,IntPtr.Zero);
        if(applied!=0) return display.DeviceName+":"+applied+":apply";
        int commit=ChangeDisplaySettingsExA(display.DeviceName,ref mode,IntPtr.Zero,0,IntPtr.Zero);
        return display.DeviceName+":"+applied+":"+commit;
      }}
      return display.DeviceName+":MODE_MISSING:"+String.Join(",",available.ToArray());
    }}
    return "MISSING";
  }}
}}
'@
$result=[CloudGamingDisplayMode]::Apply({width},{height})
if ($result -eq 'MISSING') {{ throw 'VDD display output was not found' }}
if ($result -notmatch ':[0-9]+:[0-9]+$') {{ throw "VDD display mode call failed: $result" }}
Add-Type -AssemblyName System.Windows.Forms
Start-Sleep -Milliseconds 500
$screen=[Windows.Forms.Screen]::AllScreens | Where-Object {{
  $_.Bounds.Width -eq {width} -and $_.Bounds.Height -eq {height}
}} | Select-Object -First 1
if (!$screen) {{
    $actual=@([Windows.Forms.Screen]::AllScreens | ForEach-Object {{
        "$($_.DeviceName)=$($_.Bounds.Width)x$($_.Bounds.Height)"
    }}) -join ','
    throw "VDD mode call returned $result but the desktop is $actual"
}}
$result | Set-Content -LiteralPath '{MODE_RESULT}' -Encoding UTF8
"""
    customer_console = Path(__file__).resolve().parents[1] / "guest" / "windows" / "CustomerConsole.cs"
    source = customer_console.read_bytes()
    mode_script = r"C:\ProgramData\CloudGamingV2\CloudGamingVddMode.ps1"
    customer_console_path = r"C:\ProgramData\CloudGamingV2\CustomerConsole.cs"
    script = script.replace("__FLAGS__", "0x00000001|0x00000010" if primary else "0x00000001")
    if stage_displayconfig(agent) != "DISPLAYCONFIG_READY":
        raise RuntimeError("The reviewed DisplayConfig module was not staged")
    with ready_agent(agent, timeout=30) as send:
        WindowsSaveQga._write(send, customer_console_path, source)
        WindowsSaveQga._write(send, mode_script, script.encode("utf-8-sig"))
    parent_script = r"""
$ErrorActionPreference = 'Stop'
$consoleSource = 'C:\ProgramData\CloudGamingV2\CustomerConsole.cs'
$modeScript = 'C:\ProgramData\CloudGamingV2\CloudGamingVddMode.ps1'
& icacls.exe $consoleSource /grant '*S-1-5-32-545:RX' | Out-Null
& icacls.exe $modeScript /grant '*S-1-5-32-545:RX' | Out-Null
Add-Type -Path $consoleSource
$seat = @('pcg-idle', 'pcg-client', 'pcg-dev') | ForEach-Object {
    $account = Get-LocalUser -Name $_ -ErrorAction SilentlyContinue
    if (!$account -or !$account.Enabled) { return }
    $active = if ($_ -eq 'pcg-dev') {
        [CustomerConsole]::IsDeveloperOwnedBy($account.SID.Value)
    } else {
        [CustomerConsole]::DescribeConsole($account.SID.Value).EndsWith('-verified')
    }
    if ($active) {
        [pscustomobject]@{ Name = $_; Sid = $account.SID.Value }
    }
} | Select-Object -First 1
if (!$seat) { throw 'No verified interactive seat owns the console' }
$resultRoot = Split-Path -Parent '__MODE_RESULT__'
$null = [IO.Directory]::CreateDirectory($resultRoot)
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetAccessRuleProtection($true, $false)
$acl.SetOwner([Security.Principal.SecurityIdentifier]::new('S-1-5-18'))
foreach ($sid in @('S-1-5-18', 'S-1-5-32-544')) {
    $rule = [Security.AccessControl.FileSystemAccessRule]::new(
        [Security.Principal.SecurityIdentifier]::new($sid),
        'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}
$rule = [Security.AccessControl.FileSystemAccessRule]::new(
    [Security.Principal.SecurityIdentifier]::new($seat.Sid),
    'Modify', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
$acl.AddAccessRule($rule)
Set-Acl -LiteralPath $resultRoot -AclObject $acl
$result = '__MODE_RESULT__'
[IO.File]::Delete($result)
$arguments = '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File ' +
    $modeScript
$powerShell = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
$exit = if ($seat.Name -eq 'pcg-dev') {
    [CustomerConsole]::RunDeveloper($seat.Sid, $powerShell, $arguments, 45000)
} else {
    [CustomerConsole]::Run($seat.Sid, $powerShell, $arguments, 45000)
}
if ($exit -ne 0) {
    throw "Interactive VDD mode process failed with exit code $exit"
}
if (!(Test-Path -LiteralPath $result -PathType Leaf)) {
    throw 'Interactive VDD mode process produced no result'
}
'DISPLAY_MODE:' + [IO.File]::ReadAllText($result).Trim()
"""
    parent_script = parent_script.replace("__MODE_RESULT__", MODE_RESULT)
    return run(agent, parent_script, timeout=60)


def main():
    parser = ArgumentParser()
    parser.add_argument("agent", type=Path)
    parser.add_argument("action", choices=(
        "inspect", "install", "create-vdd", "remove-vdd", "mode", "mode-dormant",
        "enable-vdd", "disable-vdd", "disable-titan", "remove-active-titan", "remove"))
    parser.add_argument("archive", nargs="?", type=Path)
    parser.add_argument("--width", type=int, default=2560, choices=(1920, 2560))
    parser.add_argument("--height", type=int, default=1440, choices=(1080, 1440))
    args = parser.parse_args()
    if (args.width, args.height) not in ((1920, 1080), (2560, 1440)):
        parser.error("unsupported VDD mode")
    if args.action == "inspect":
        print(inspect(args.agent))
    elif args.action == "install":
        if args.archive is None:
            parser.error("install requires the reviewed driver archive")
        print(json.dumps(
            install(args.agent, args.archive, args.width, args.height), indent=2))
    elif args.action == "create-vdd":
        print(create_device(args.agent))
    elif args.action == "remove-vdd":
        print(remove_device(args.agent))
    elif args.action == "mode":
        print(json.dumps({"mode": set_mode(args.agent, args.width, args.height),
                          "inspect": inspect(args.agent)}, indent=2))
    elif args.action == "mode-dormant":
        print(json.dumps({"mode": set_mode(args.agent, args.width, args.height, primary=False),
                          "inspect": inspect(args.agent)}, indent=2))
    elif args.action == "enable-vdd":
        print(set_vdd_enabled(args.agent, True))
    elif args.action == "disable-vdd":
        print(set_vdd_enabled(args.agent, False))
    elif args.action == "disable-titan":
        print(disable_titan(args.agent))
    elif args.action == "remove-active-titan":
        print(remove_active_titan(args.agent))
    else:
        print(remove(args.agent))


if __name__ == "__main__":
    main()
