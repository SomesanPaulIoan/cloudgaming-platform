# Capture and OCR the limited customer seat's primary screen so an operator
# can read the current official dialog without persisting pixels or text.
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($identity.Name -notmatch '\\pcg-[a-z0-9]{1,16}$' -or
    (Get-Process -Id $PID).SessionId -eq 0 -or
    $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Only the limited interactive customer seat may OCR its screen.'
}

Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
$memory = New-Object System.IO.MemoryStream
$bitmap.Save($memory, [System.Drawing.Imaging.ImageFormat]::Png)
$graphics.Dispose()
$bitmap.Dispose()
$memory.Position = 0

$decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime]
$resultType = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$ocrType = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$language = [Windows.Globalization.Language,Windows.Foundation,ContentType=WindowsRuntime]::new('en-US')
$engine = $ocrType::TryCreateFromLanguage($language)
if (!$engine) { throw 'No OCR engine.' }

$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
    $_.GetParameters().Length -eq 1
} | Select-Object -First 1
function Wait-Ocr($Operation, [type]$T) {
    $task = $asTask.MakeGenericMethod($T).Invoke($null, @($Operation))
    if (!$task.Wait(8000)) { throw 'OCR timed out.' }
    $task.Result
}

$stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
$decoder = Wait-Ocr ($decoderType::CreateAsync($stream)) $decoderType
$image = Wait-Ocr ($decoder.GetSoftwareBitmapAsync()) $bitmapType
$text = (Wait-Ocr ($engine.RecognizeAsync($image)) $resultType).Text
$image.Dispose()
$stream.Dispose()
$memory.Dispose()
[IO.File]::WriteAllText('P:\Profile\screen-ocr.txt', $text)
'SCREEN_OCR_DONE ' + $text.Length
