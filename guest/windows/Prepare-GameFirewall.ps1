param([Parameter(Mandatory)][ValidateSet(1091500, 1174180, 990080, 271590, 3240220, 730, 570, 2357570, 578080, 236390, 230410)][int]$AppId)

$ErrorActionPreference = 'Stop'
if (![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {
    throw 'Game firewall provisioning requires the guest provisioning account.'
}

# QAPilot runs in the customer PowerShell host and opens only the reviewed ICE
# port range. Without this explicit program/port rule Windows creates an
# interactive PowerShell TCP/UDP prompt whose PickerHost can steal focus.
$pilot = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$pilotItem = Get-Item -LiteralPath $pilot -Force
if ($pilotItem.PSIsContainer -or
        ($pilotItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'The reviewed QAPilot host path is invalid.'
}
foreach ($name in @(
        'CloudGaming Pilot Streaming (TCP-In)',
        'CloudGaming Pilot Streaming (UDP-In)')) {
    Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue |
        Remove-NetFirewallRule
}
New-NetFirewallRule -DisplayName 'CloudGaming Pilot Streaming (TCP-In)' `
    -Direction Inbound -Action Allow -Program $pilot -Protocol TCP `
    -LocalPort 50000-52999 -Profile Any | Out-Null
New-NetFirewallRule -DisplayName 'CloudGaming Pilot Streaming (UDP-In)' `
    -Direction Inbound -Action Allow -Program $pilot -Protocol UDP `
    -LocalPort 50000-52999 -Profile Any | Out-Null

# Replace prompt-generated PowerShell blocks with the reviewed rules above.
Get-NetFirewallRule -Name 'TCP Query User*','UDP Query User*' `
    -ErrorAction SilentlyContinue |
    Where-Object {
        $filter = Get-NetFirewallApplicationFilter -AssociatedNetFirewallRule $_
        $_.DisplayName -eq 'Windows PowerShell' -and
        $_.Direction -eq 'Inbound' -and $_.Action -eq 'Block' -and
        $filter.Program -eq $pilot
    } |
    Remove-NetFirewallRule
Get-CimInstance Win32_Process -Filter "Name='PickerHost.exe'" `
    -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match 'FirewallNotificationDialogServer' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

if ($AppId -notin @(570, 230410, 2357570)) {
    'GAME_FIREWALL_READY'
    return
}

if ($AppId -eq 570) {
    $launcher = 'G:\SteamLibrary\steamapps\common\dota 2 beta\game\bin\win64\dota2.exe'
    $publisher = '(?:^|,\s*)(?:CN|O)=Valve\b'
    $required = @(
        'CloudGaming Dota 2 (TCP-In)',
        'CloudGaming Dota 2 (TCP-Out)',
        'CloudGaming Dota 2 (UDP-In)',
        'CloudGaming Dota 2 (UDP-Out)'
    )
} elseif ($AppId -eq 230410) {
    $launcher = 'G:\SteamLibrary\steamapps\common\Warframe\Tools\Launcher.exe'
    $publisher = '(?:^|,\s*)(?:CN|O)=\s*"?Digital Extremes'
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
} else {
    $launcher = 'G:\SteamLibrary\steamapps\common\Overwatch\Overwatch.exe'
    $publisher = '(?:^|,\s*)(?:CN|O)=\s*"?Blizzard Entertainment'
    $required = @(
        'CloudGaming Overwatch 2 (TCP-In)',
        'CloudGaming Overwatch 2 (TCP-Out)',
        'CloudGaming Overwatch 2 (UDP-In)',
        'CloudGaming Overwatch 2 (UDP-Out)'
    )
}

$item = Get-Item -LiteralPath $launcher -Force
$signature = Get-AuthenticodeSignature -LiteralPath $launcher
if ($item.PSIsContainer -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        $signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.Subject -notmatch $publisher) {
    throw "The AppID $AppId executable did not pass publisher validation."
}

$missing = @($required | Where-Object {
    !(Get-NetFirewallRule -DisplayName $_ -ErrorAction SilentlyContinue)
})
if ($missing.Count -and $AppId -eq 570) {
    # Dota's first-run network prompt is raised by the signed game binary. The
    # SYSTEM provisioning step creates program-scoped rules before the limited
    # customer session can receive an interactive firewall or UAC prompt.
    New-NetFirewallRule -DisplayName 'CloudGaming Dota 2 (TCP-In)' `
        -Direction Inbound -Action Allow -Program $launcher -Protocol TCP `
        -Profile Any | Out-Null
    New-NetFirewallRule -DisplayName 'CloudGaming Dota 2 (UDP-In)' `
        -Direction Inbound -Action Allow -Program $launcher -Protocol UDP `
        -Profile Any | Out-Null
    New-NetFirewallRule -DisplayName 'CloudGaming Dota 2 (TCP-Out)' `
        -Direction Outbound -Action Allow -Program $launcher -Protocol TCP `
        -Profile Any | Out-Null
    New-NetFirewallRule -DisplayName 'CloudGaming Dota 2 (UDP-Out)' `
        -Direction Outbound -Action Allow -Program $launcher -Protocol UDP `
        -Profile Any | Out-Null
} elseif ($missing.Count -and $AppId -eq 230410) {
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
} elseif ($missing.Count -and $AppId -eq 2357570) {
    # Windows records an interactive "Cancel" as an app-wide inbound block.
    # Replace only that prompt-generated rule with the reviewed, port-scoped
    # provisioning rules below.
    Get-NetFirewallRule -Name 'TCP Query User*','UDP Query User*' `
        -ErrorAction SilentlyContinue |
        Where-Object {
            $_.DisplayName -eq 'Overwatch Application' -and
            $_.Direction -eq 'Inbound' -and $_.Action -eq 'Block'
        } |
        Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName 'CloudGaming Overwatch 2 (TCP-In)' `
        -Direction Inbound -Action Allow -Program $launcher -Protocol TCP `
        -LocalPort 1119,3724,6113 -Profile Any | Out-Null
    New-NetFirewallRule -DisplayName 'CloudGaming Overwatch 2 (UDP-In)' `
        -Direction Inbound -Action Allow -Program $launcher -Protocol UDP `
        -LocalPort 3478-3479,5060,5062,6250,12000-64000 -Profile Any | Out-Null
    New-NetFirewallRule -DisplayName 'CloudGaming Overwatch 2 (TCP-Out)' `
        -Direction Outbound -Action Allow -Program $launcher -Protocol TCP `
        -Profile Any | Out-Null
    New-NetFirewallRule -DisplayName 'CloudGaming Overwatch 2 (UDP-Out)' `
        -Direction Outbound -Action Allow -Program $launcher -Protocol UDP `
        -Profile Any | Out-Null
}
$missing = @($required | Where-Object {
    !(Get-NetFirewallRule -DisplayName $_ -ErrorAction SilentlyContinue)
})
if ($missing.Count) {
    throw "AppID $AppId firewall provisioning is incomplete: $($missing -join ', ')"
}
'GAME_FIREWALL_READY'
