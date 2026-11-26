# An interactive, bounded Direct3D11 present loop for the private QA console.
[CmdletBinding()]
param([Parameter(Mandatory)]
      [ValidatePattern('^http://10\.0\.2\.2:18751/[a-zA-Z0-9_-]{32}/whip$')][string]$Endpoint,
      [switch]$LocalDxgi,
      [switch]$Nvidia)
$ErrorActionPreference = 'Stop'
$AdapterIndex = -1
if ($Nvidia) {
    $inventory = Join-Path $env:TEMP 'cloudgaming-qa-graphics.json'
    $adapterInventory = Get-Content -Raw -LiteralPath $inventory | ConvertFrom-Json
    $adapters = @($adapterInventory |
        Where-Object {$_.Vendor -eq 4318 -and $_.Name -eq 'NVIDIA GeForce RTX 4090' -and
                      -not $_.Software -and $_.D3D11 -eq '0x00000000'})
    if ($adapters.Count -gt 1) {
        $adapters = @($adapters | Where-Object {$_.Outputs | Where-Object {$_.Attached}})
    }
    if ($adapters.Count -ne 1 -or $adapters[0].Index -lt 0 -or $adapters[0].Index -gt 15) {
        throw 'Expected one enumerated hardware RTX 4090 render adapter.'
    }
    $AdapterIndex = [int]$adapters[0].Index
}
$root = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64','Machine')
if (-not $root) { $root = 'C:\gstreamer\1.0\msvc_x86_64' }
$gst = Join-Path $root 'bin\gst-launch-1.0.exe'
$argsRender = @('-v','videotestsrc','is-live=true','pattern=ball','!',
 'video/x-raw,format=BGRA,width=1920,height=1080,framerate=60/1','!','d3d11upload','!',
 'fpsdisplaysink','text-overlay=false',
 "video-sink=`"d3d11videosink adapter=$AdapterIndex`"",'fps-update-interval=1000','sync=true')
$renderLog = Join-Path $env:TEMP 'cloudgaming-direct3d-render.log'
$probeLog = Join-Path $env:TEMP 'cloudgaming-direct3d-sender.log'
$renderer = Start-Process $gst -ArgumentList $argsRender -PassThru -RedirectStandardOutput $renderLog
$sender = $null
try {
    if ($LocalDxgi) {
        Start-Sleep -Seconds 3
        if ($renderer.HasExited) { throw 'The Direct3D test renderer exited.' }
        # DXGI exercises the local display only. Output is discarded inside the guest.
        $dxgi = @('-v','d3d11screencapturesrc','capture-api=dxgi','monitor-index=0','num-buffers=180','!',
            'video/x-raw(memory:D3D11Memory),framerate=60/1','!','fpsdisplaysink',
            'video-sink=fakesink','text-overlay=false','sync=false','fps-update-interval=1000')
        $dxgiLog = Join-Path $env:TEMP 'cloudgaming-direct3d-dxgi.log'
        $dxgiError = Join-Path $env:TEMP 'cloudgaming-direct3d-dxgi.stderr'
        $sender = Start-Process $gst -ArgumentList $dxgi -PassThru -RedirectStandardOutput $dxgiLog -RedirectStandardError $dxgiError
        $null = $sender.Handle
        if (-not $sender.WaitForExit(25000)) { throw 'Local DXGI capture deadline exceeded.' }
        exit $sender.ExitCode
    }
    for ($i=0; $i -lt 60; $i++) {
        $renderer.Refresh()
        if ($renderer.HasExited) { throw 'Direct3D renderer exited.' }
        if ($renderer.MainWindowHandle -ne [IntPtr]::Zero -and $renderer.MainWindowTitle -match 'Direct3D|D3D11') { break }
        Start-Sleep -Milliseconds 250
    }
    if ($renderer.MainWindowHandle -eq [IntPtr]::Zero -or $renderer.MainWindowTitle -notmatch 'Direct3D|D3D11') {
        "Direct3D window was not selected. Process title: $($renderer.MainWindowTitle)" | Add-Content $renderLog
        throw 'Expected the Direct3D test window.'
    }
    Add-Type -AssemblyName System.Windows.Forms
    $display = [Windows.Forms.Screen]::AllScreens | Where-Object {
        $_.Bounds.Width -eq 1920 -and $_.Bounds.Height -eq 1080
    } | Select-Object -First 1
    if ($display) {
        Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class QAWindowPlacement {
    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool SetWindowPos(IntPtr window, IntPtr insertAfter, int x, int y,
        int width, int height, uint flags);
}
'@
        $area = $display.WorkingArea
        if (-not [QAWindowPlacement]::SetWindowPos($renderer.MainWindowHandle, [IntPtr]::Zero,
            $area.X, $area.Y, $area.Width, $area.Height, 0x0014)) {
            throw 'Could not place the test window on the 1080p output.'
        }
        Start-Sleep -Seconds 2
        $renderer.Refresh()
    }
    $test = Join-Path $PSScriptRoot 'Test-QAWebRtc.ps1'
    $sender = Start-Process "$PSHOME\powershell.exe" -WindowStyle Hidden -PassThru -RedirectStandardError $probeLog -ArgumentList @(
        '-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned','-File',('"{0}"' -f $test),
        '-Endpoint',$Endpoint,'-PatternWindowPid',$renderer.Id,'-Direct3DPattern','-AdapterIndex',$AdapterIndex)
    $null=$sender.Handle
    if (-not $sender.WaitForExit(100000)) { throw 'Direct3D capture exceeded its deadline.' }
    exit $sender.ExitCode
} finally {
    if ($sender -and -not $sender.HasExited) { Stop-Process -InputObject $sender -Force }
    if (-not $renderer.HasExited) { Stop-Process -InputObject $renderer -Force }
}
