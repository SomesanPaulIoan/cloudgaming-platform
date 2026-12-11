param([Parameter(Mandatory)][string]$Path)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime]
$resultType = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$ocrType = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$engine = $ocrType::TryCreateFromUserProfileLanguages()
if (!$engine) { throw 'No OCR engine for the user profile languages.' }
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
    $_.GetParameters().Length -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
if (!$asTask) { throw 'No AsTask bridge.' }
function Wait-Ocr($Operation, [type]$ResultType) {
    $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    if (!$task.Wait(8000)) { throw 'OCR timeout.' }
    $task.Result
}
$stream = [System.IO.File]::OpenRead($Path)
$random = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($stream)
try {
    $decoder = Wait-Ocr ($decoderType::CreateAsync($random)) $decoderType
    try {
        $image = Wait-Ocr ($decoder.GetSoftwareBitmapAsync()) $bitmapType
        try {
            $result = Wait-Ocr ($engine.RecognizeAsync($image)) $resultType
            $result.Text
        } finally { $image.Dispose() }
    } finally { }
} finally { $stream.Dispose() }
