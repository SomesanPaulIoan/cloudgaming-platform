# Private input client for the verified interactive GTA process.
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[A-Za-z0-9_-]{32}/control$')]
    [string]$Endpoint
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Get-QAGameImage.ps1')
$session = (Get-Process -Id $PID).SessionId
$expected = 'G:\SteamLibrary\steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if ($session -eq 0 -or $identity.Name -notmatch '\\pcgqa$') { throw 'Pilot console required.' }
$matches = @(Get-Process GTA5_Enhanced -ErrorAction Stop | Where-Object {
    $_.SessionId -eq $session -and $_.MainWindowHandle -ne 0 -and [QAGameImage]::Path($_.Id) -eq $expected
})
if ($matches.Count -ne 1) { throw 'Verified GTA window required.' }
$game = $matches[0]
$handle = $game.MainWindowHandle
Add-Type @'
using System;
using System.Net;
using System.Runtime.InteropServices;
public sealed class QAInputHttp : WebClient {
    protected override WebRequest GetWebRequest(Uri uri) {
        var req = base.GetWebRequest(uri);
        req.Timeout = 450;
        var http = req as HttpWebRequest;
        if (http != null) { http.ReadWriteTimeout = 450; http.AllowAutoRedirect = false; }
        return req;
    }
}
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
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    public static bool Foreground(IntPtr window, int pid) {
        uint owner;
        return window != IntPtr.Zero && GetForegroundWindow() == window &&
            GetWindowThreadProcessId(window, out owner) != 0 && owner == (uint)pid;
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
        var input = new Input();
        input.value.mouse.x=dx; input.value.mouse.y=dy; input.value.mouse.flags=flags;
        return Send(input);
    }
    static bool Send(Input input) { return SendInput(1,new[] {input},Marshal.SizeOf(typeof(Input)))==1; }
}
'@
$client = [QAInputHttp]::new()
$client.Proxy = $null
$held = [Collections.Generic.HashSet[int]]::new()
$mouse = 0
$last = -1
$accepted = 0
$received = 0
$focused = 0
$attempted = 0
$maxAge = 0
$totalAge = 0
$ageSamples = 0
$activationRequested = $false
$receipt = Join-Path $env:TEMP "cloudgaming-qa-input-status.txt"
Set-Content -LiteralPath $receipt -Value "READY"
function Release-Input {
    foreach ($key in $held) { $null = [QAPilotInput]::Keyboard($key,$false) }
    $held.Clear()
    if ($script:mouse -band 1) { $null = [QAPilotInput]::Pointer(0,0,4) }
    if ($script:mouse -band 2) { $null = [QAPilotInput]::Pointer(0,0,16) }
    $script:mouse = 0
}
try {
    while (!$game.HasExited) {
        $poll = [Diagnostics.Stopwatch]::StartNew()
        try { $state = $client.DownloadString($Endpoint) | ConvertFrom-Json }
        catch {
            Release-Input
            if ($_.Exception.InnerException.Response.StatusCode -eq 410) { break }
            Start-Sleep -Milliseconds 100
            continue
        }
        # A stalled GET can return a state that was fresh only when the host read it.
        $ageBound = if ($null -ne $state.age_ms) { [int]$state.age_ms + $poll.ElapsedMilliseconds } else { $null }
        if ($null -ne $ageBound -and $ageBound -ge 350) { $state.seq = -1 }
        if ($state.seq -ge 0) { $received++ }
        if ($state.seq -ge 0 -and !$activationRequested) {
            $activationRequested = $true
            if (![QAPilotInput]::Foreground($handle,$game.Id)) {
                $shell = New-Object -ComObject WScript.Shell
                $null = $shell.AppActivate($game.Id)
                $null = [QAPilotInput]::SetForegroundWindow($handle)
            }
        }
        $inFocus = [QAPilotInput]::Foreground($handle,$game.Id)
        if ($state.seq -ge 0 -and $inFocus) { $focused++ }
        if ($state.seq -lt 0 -or !$inFocus) {
            Release-Input
            $last = [Math]::Max($last,[long]$state.seq)
        } elseif ($state.seq -gt $last) {
            $last = [long]$state.seq
            if ($null -ne $state.age_ms) {
                $maxAge = [Math]::Max($maxAge, [int]$state.age_ms)
                $totalAge += [int]$state.age_ms
                $ageSamples++
            }
            foreach ($key in @($held | Where-Object {$_ -notin $state.keys})) {
                $null = [QAPilotInput]::Keyboard($key,$false)
                $null = $held.Remove($key)
            }
            foreach ($key in $state.keys) {
                if ($key -notin 48..57 -and $key -notin 65..90 -and $key -notin @(13,16,27,32,37,38,39,40)) { continue }
                if (!$held.Contains($key) -and [QAPilotInput]::Foreground($handle,$game.Id)) {
                    $attempted++
                    if ([QAPilotInput]::Keyboard($key,$true)) { $null = $held.Add($key); $accepted++ }
                }
            }
            if ([QAPilotInput]::Foreground($handle,$game.Id)) {
                if (($mouse -bxor $state.buttons) -band 1) { $null = [QAPilotInput]::Pointer(0,0,$(if ($state.buttons -band 1) {2} else {4})) }
                if (($mouse -bxor $state.buttons) -band 2) { $null = [QAPilotInput]::Pointer(0,0,$(if ($state.buttons -band 2) {8} else {16})) }
                $mouse = $state.buttons
                if (($state.dx -or $state.dy) -and $null -ne $ageBound -and $ageBound -le 75) {
                    if ([QAPilotInput]::Pointer($state.dx,$state.dy,1)) { $accepted++ }
                }
            }
        }
        Start-Sleep -Milliseconds 24
    }
} finally {
    Release-Input
    $client.Dispose()
    $meanAge = if ($ageSamples) { [Math]::Round($totalAge / $ageSamples, 1) } else { $null }
    Set-Content -LiteralPath $receipt -Value ("RELEASED accepted=$accepted attempted=$attempted received=$received focused=$focused inputQueueSamples=$ageSamples inputQueueMeanMs=$meanAge inputQueueMaxMs=$maxAge")
}
