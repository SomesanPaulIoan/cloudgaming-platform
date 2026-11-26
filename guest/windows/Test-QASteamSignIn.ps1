# Local check of the official Steam sign-in surface in the interactive QA session.
$ErrorActionPreference = 'Stop'
$session = (Get-Process -Id $PID).SessionId
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if ($session -eq 0 -or $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'The limited interactive user is required.'
}
$steam = Join-Path ${env:ProgramFiles(x86)} 'Steam\steam.exe'
$file = Get-Item -LiteralPath $steam
if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected Steam executable.' }
$signature = Get-AuthenticodeSignature -LiteralPath $steam
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(CN|O)=Valve') {
    throw 'The installed Steam executable did not pass Valve signature verification.'
}
$dir = Split-Path $steam
Start-Process -FilePath $steam -WorkingDirectory $dir
$clock = [Diagnostics.Stopwatch]::StartNew()
$signIn = $false
for ($i=0; $i -lt 28; $i++) {
    foreach ($p in (Get-Process -Name steam,steamwebhelper -ErrorAction SilentlyContinue)) {
        if ($p.SessionId -eq $session -and $p.MainWindowHandle -ne [IntPtr]::Zero -and $p.Path -and
            $p.Path.StartsWith($dir + '\', [StringComparison]::OrdinalIgnoreCase) -and
            $p.MainWindowTitle -match '^Sign in to Steam$|^Steam Login$') {
            $signIn = $true
            break
        }
    }
    if ($signIn) { break }
    Start-Sleep -Seconds 2
}
@{signed_steam=$true;official_sign_in_visible=$signIn;elapsed_ms=$clock.ElapsedMilliseconds;
   authenticated=$false} | ConvertTo-Json -Compress |
   Set-Content -LiteralPath (Join-Path $env:TEMP 'cloudgaming-qa-steam-signin.json') -Encoding UTF8
