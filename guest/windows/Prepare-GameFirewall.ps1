param([Parameter(Mandatory)][ValidateSet(230410)][int]$AppId)

$ErrorActionPreference = 'Stop'
if (![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {
    throw 'Game firewall provisioning requires the guest provisioning account.'
}

$launcher = 'G:\SteamLibrary\steamapps\common\Warframe\Tools\Launcher.exe'
$item = Get-Item -LiteralPath $launcher -Force
$signature = Get-AuthenticodeSignature -LiteralPath $launcher
if ($item.PSIsContainer -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        $signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.Subject -notmatch
        '(?:^|,\s*)(?:CN|O)=\s*"?Digital Extremes') {
    throw "The AppID $AppId launcher did not pass publisher validation."
}

$required = @(
    'Warframe Steam Launcher (TCP-In)',
    'Warframe Steam Launcher (TCP-Out)',
    'Warframe Steam Game 64-bit (UDP-In)',
    'Warframe Steam Game 64-bit (UDP-Out)',
    'Warframe Steam Game 64-bit (TCP-In)',
    'Warframe Steam Game 64-bit (TCP-Out)',
    'Warframe Steam RemoteCrashSender (TCP-In)',
    'Warframe Steam RemoteCrashSender (TCP-Out)'
)
$missing = @($required | Where-Object {
    !(Get-NetFirewallRule -DisplayName $_ -ErrorAction SilentlyContinue)
})
if ($missing.Count) {
    # The signed publisher launcher owns the reviewed rule definitions. Run
    # that setup once as SYSTEM so it never appears on the limited desktop.
    $process = Start-Process -FilePath $launcher `
        -ArgumentList @('-cluster:public', '-registry:Steam') `
        -WorkingDirectory (Split-Path $launcher) -PassThru -WindowStyle Hidden
    try {
        for ($attempt = 0; $attempt -lt 30; ++$attempt) {
            Start-Sleep -Seconds 1
            $missing = @($required | Where-Object {
                !(Get-NetFirewallRule -DisplayName $_ -ErrorAction SilentlyContinue)
            })
            if (!$missing.Count) { break }
        }
    } finally {
        if (!$process.HasExited) {
            & "$env:SystemRoot\System32\taskkill.exe" /T /F /PID $process.Id |
                Out-Null
        }
        # The launcher starts CEF helpers in session 0. They are setup-only and
        # must not survive after the rule transaction.
        Get-CimInstance Win32_Process -Filter "Name='Launcher.exe'" |
            Where-Object { $_.SessionId -eq 0 } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    }
}
if ($missing.Count) {
    throw "Warframe firewall provisioning is incomplete: $($missing -join ', ')"
}
'GAME_FIREWALL_READY'
