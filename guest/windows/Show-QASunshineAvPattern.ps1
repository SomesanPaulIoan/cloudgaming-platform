# Standalone audiovisual stimulus for an isolated Sunshine QA capture.
$ErrorActionPreference = 'Stop'
if ((Get-Process -Id $PID).SessionId -eq 0 -or $env:USERNAME -ne 'pcgqa') {
    throw 'The interactive Windows QA account is required.'
}
Add-Type -AssemblyName PresentationCore, PresentationFramework, WindowsBase

$sampleRate = 48000
$samples = [int]($sampleRate * 0.12)
$stream = [IO.MemoryStream]::new()
$writer = [IO.BinaryWriter]::new($stream)
$writer.Write([Text.Encoding]::ASCII.GetBytes('RIFF'))
$writer.Write([int](36 + 2 * $samples))
$writer.Write([Text.Encoding]::ASCII.GetBytes('WAVEfmt '))
$writer.Write([int]16)
$writer.Write([int16]1)
$writer.Write([int16]1)
$writer.Write([int]$sampleRate)
$writer.Write([int](2 * $sampleRate))
$writer.Write([int16]2)
$writer.Write([int16]16)
$writer.Write([Text.Encoding]::ASCII.GetBytes('data'))
$writer.Write([int](2 * $samples))
for ($i = 0; $i -lt $samples; $i++) {
    $writer.Write([int16]([Math]::Sin($i * 2 * [Math]::PI * 1500 / $sampleRate) * 10000))
}
$stream.Position = 0
$player = [Media.SoundPlayer]::new($stream)
$player.Load()

$window = [Windows.Window]::new()
$window.Title = 'CloudGaming AV QA pattern'
$window.WindowStyle = 'None'
$window.WindowState = 'Maximized'
$window.ShowInTaskbar = $false
$window.Topmost = $true
$window.Background = [Windows.Media.Brushes]::Black
$sourceProbe = $null
$sourceReceipt = Join-Path $env:TEMP 'cloudgaming-sunshine-av-source.json'
$sourceCode = Join-Path $PSScriptRoot 'QA-SunshineAvSource.cs'
if (Test-Path -LiteralPath $sourceCode) {
    $gst = [Environment]::GetEnvironmentVariable('GSTREAMER_1_0_ROOT_MSVC_X86_64', 'Machine')
    if (!$gst) { $gst = 'C:\gstreamer\1.0\msvc_x86_64' }
    $env:PATH = (Join-Path $gst 'bin') + ';' + $env:PATH
    try {
        Add-Type -Path $sourceCode
        $sourceProbe = [QASunshineAvSource]::new([uint32]$PID)
    } catch {
        @{error=$_.Exception.Message} | ConvertTo-Json -Compress | Set-Content $sourceReceipt -Encoding Ascii
    }
}
$clock = [Diagnostics.Stopwatch]::StartNew()
$state = @{ lastSecond = -1; bright = $false }

$timer = [Windows.Threading.DispatcherTimer]::new()
$timer.Interval = [TimeSpan]::FromMilliseconds(8)
$timer.Add_Tick({
    $time = $clock.Elapsed.TotalMilliseconds
    if ($time -ge 21000) {
        $window.Close()
        return
    }
    $second = [int][Math]::Floor($time / 1000)
    $bright = $second -ge 3 -and ($second % 2 -eq 1) -and ($time % 1000) -lt 150
    if ($bright -and $second -ne $state.lastSecond) {
        $state.lastSecond = $second
        $window.Background = [Windows.Media.Brushes]::White
        $player.Play()
    } elseif (!$bright -and $state.bright) {
        $window.Background = [Windows.Media.Brushes]::Black
    }
    $state.bright = $bright
})
$timer.Start()
try {
    $null = $window.ShowDialog()
} finally {
    $timer.Stop()
    if ($sourceProbe) {
        $sourceProbe.Dispose()
        @{visual=$sourceProbe.Flashes; audio=$sourceProbe.Tones} |
            ConvertTo-Json -Compress | Set-Content $sourceReceipt -Encoding Ascii
    }
    $player.Dispose()
    $writer.Dispose()
}
