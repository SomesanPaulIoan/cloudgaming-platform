# Run as the limited interactive operator before collecting the GTA capture baseline.
[CmdletBinding()]
param([switch]$ExternalOnly)
$ErrorActionPreference = 'Stop'
$changedDisplay = $false
trap {
    if ($changedDisplay) {
        Start-Process "$env:SystemRoot\System32\DisplaySwitch.exe" -ArgumentList '/extend'
    }
    $_.Exception.Message | Set-Content -LiteralPath (Join-Path $env:TEMP 'cloudgaming-gta-display.failure')
    exit 1
}
$exe = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
$session = (Get-Process -Id $PID).SessionId
$game = @(Get-Process -Name GTA5_Enhanced -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -eq $exe -and $_.SessionId -eq $session -and $_.MainWindowHandle })
if ($session -eq 0 -or $game.Count -ne 1) { throw 'Expected one installed GTA Enhanced window.' }
$inventory = Get-Content -Raw -LiteralPath (Join-Path $env:TEMP 'cloudgaming-qa-graphics.json') | ConvertFrom-Json
$screenNames = @($inventory | Where-Object {$_.Vendor -eq 4318} | ForEach-Object {
    $_.Outputs | Where-Object {$_.Attached -and (
        ($_.Width -eq 1920 -and $_.Height -eq 1080) -or
        ($_.Width -eq 2560 -and $_.Height -eq 1440))}
} | ForEach-Object { [regex]::Match($_.Name, 'DISPLAY\d+$').Value })
Add-Type -AssemblyName System.Windows.Forms
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QAPlacement {
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hwnd, int command);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("user32.dll", SetLastError=true)] public static extern bool SetWindowPos(
        IntPtr hwnd, IntPtr after, int x, int y, int width, int height, uint flags);

}
'@
[void][QAPlacement]::SetProcessDPIAware()
$target = @([Windows.Forms.Screen]::AllScreens | Where-Object {
    [regex]::Match($_.DeviceName, 'DISPLAY\d+$').Value -in $screenNames
})
if ($target.Count -ne 1) { throw 'Expected one active qualified NVIDIA monitor.' }
if ($ExternalOnly) {
    $device = $target[0].DeviceName
    $changedDisplay = $true
    & "$env:SystemRoot\System32\DisplaySwitch.exe" /external
    Start-Sleep -Seconds 3
    $target = @([Windows.Forms.Screen]::AllScreens | Where-Object { $_.DeviceName -eq $device -and $_.Primary })
    if ($target.Count -ne 1) {
        throw 'Windows did not select the NVIDIA output.'
    }
}
$hwnd = $game[0].MainWindowHandle
$before = [Windows.Forms.Screen]::FromHandle($hwnd).DeviceName
if ([QAPlacement]::IsIconic($hwnd)) { [void][QAPlacement]::ShowWindow($hwnd, 9) }
if ($before -ne $target[0].DeviceName) {
    $b = $target[0].Bounds
    if (-not [QAPlacement]::SetWindowPos($hwnd,[IntPtr]::Zero,$b.X,$b.Y,$b.Width,$b.Height,0x0040)) {
        throw 'Could not place GTA on the NVIDIA output.'
    }
}
$foreground = [QAPlacement]::SetForegroundWindow($hwnd)
Start-Sleep -Seconds 2
$game[0].Refresh()
if ($game[0].HasExited -or $game[0].MainWindowHandle -ne $hwnd) {
    throw 'GTA closed or replaced its window during the display change.'
}
$after = [Windows.Forms.Screen]::FromHandle($hwnd).DeviceName
@{before=$before;after=$after;target=$target[0].DeviceName;foreground_requested=$foreground;
  minimized=[QAPlacement]::IsIconic($hwnd)} | ConvertTo-Json -Compress |
  Set-Content -LiteralPath (Join-Path $env:TEMP 'cloudgaming-gta-display.json')
if ($after -ne $target[0].DeviceName) { throw 'GTA is on a different display.' }
