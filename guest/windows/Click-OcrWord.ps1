param([Parameter(Mandatory)][string]$Pattern)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($identity.Name -notmatch '\\pcg-[a-z0-9]{1,16}$' -or
    (Get-Process -Id $PID).SessionId -eq 0 -or
    $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Only the limited interactive customer seat may click.'
}
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -Path (Join-Path $PSScriptRoot 'QAPilotSendInput.cs')

$bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
$memory = New-Object System.IO.MemoryStream
$bitmap.Save($memory, [System.Drawing.Imaging.ImageFormat]::Png)
$bmpWidth = $bitmap.Width
$bmpHeight = $bitmap.Height
$graphics.Dispose(); $bitmap.Dispose(); $memory.Position = 0

$decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime]
$resultType = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$ocrType = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$engine = $ocrType::TryCreateFromUserProfileLanguages()
if (!$engine) { throw 'No OCR engine.' }
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
    $_.GetParameters().Length -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Wait-Ocr($Operation, [type]$ResultType) {
    $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    if (!$task.Wait(8000)) { throw 'OCR timeout.' }
    $task.Result
}
$random = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
$decoder = Wait-Ocr ($decoderType::CreateAsync($random)) $decoderType
$image = Wait-Ocr ($decoder.GetSoftwareBitmapAsync()) $bitmapType
$result = Wait-Ocr ($engine.RecognizeAsync($image)) $resultType
$target = $null
$candidate = $null
foreach ($line in $result.Lines) {
    foreach ($word in $line.Words) {
        if ($word.Text -imatch $Pattern) {
            # Prefer the bottom-most match: the dialog title also contains the
            # pattern while the clickable button sits near the bottom.
            if (!$candidate -or $word.BoundingRect.Y -gt $candidate.Y) {
                $candidate = $word.BoundingRect
            }
        }
    }
}
$target = $candidate
$image.Dispose(); $memory.Dispose()
if (!$target) { 'OCR_WORD_NOT_FOUND'; exit 0 }
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class ScreenMetrics {
    [DllImport("user32.dll")] public static extern int GetSystemMetrics(int nIndex);
}
"@
$physicalWidth = [ScreenMetrics]::GetSystemMetrics(0)
$physicalHeight = [ScreenMetrics]::GetSystemMetrics(1)
$scaleX = if ($bmpWidth -gt 0) { $physicalWidth / [double]$bmpWidth } else { 1.0 }
$scaleY = if ($bmpHeight -gt 0) { $physicalHeight / [double]$bmpHeight } else { 1.0 }
$x = [int](($target.X + $target.Width / 2) * $scaleX)
$y = [int](($target.Y + $target.Height / 2) * $scaleY)
[System.Windows.Forms.Cursor]::Position = New-Object System.Drawing.Point $x, $y
Start-Sleep -Milliseconds 80
[void][QAPilotInput]::Pointer(0, 0, 2)
Start-Sleep -Milliseconds 45
[void][QAPilotInput]::Pointer(0, 0, 4)
'OCR_WORD_CLICKED ' + $x + ',' + $y
