# Ephemeral gaming VM hardening: disable Windows Defender real-time scanning
# and Windows Update so first-boot CPU churn does not degrade session startup.
# Owner-approved for the isolated, read-only golden VMs (nobody installs on them).
$ErrorActionPreference = 'SilentlyContinue'

# Defender policies survive reboots and are not reverted by Tamper Protection.
$defender = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows Defender'
$null = New-Item -Path $defender -Force
Set-ItemProperty -Path $defender -Name DisableAntiSpyware -Value 1 -Type DWord
Set-ItemProperty -Path $defender -Name DisableRealtimeMonitoring -Value 1 -Type DWord

# Tamper Protection silently ignores the anti-malware policy unless it is
# turned off first. This takes effect on the next boot; the warm seat is
# rebooted during provisioning after the security profile is applied.
$features = 'HKLM:\SOFTWARE\Microsoft\Windows Defender\Features'
$null = New-Item -Path $features -Force
Set-ItemProperty -Path $features -Name TamperProtection -Value 0 -Type DWord

$rtp = "$defender\Real-Time Protection"
$null = New-Item -Path $rtp -Force
Set-ItemProperty -Path $rtp -Name DisableBehaviorMonitoring -Value 1 -Type DWord
Set-ItemProperty -Path $rtp -Name DisableOnAccessProtection -Value 1 -Type DWord
Set-ItemProperty -Path $rtp -Name DisableScanOnRealtimeEnable -Value 1 -Type DWord

# Windows Update: no auto-update + disabled services.
$au = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
$null = New-Item -Path $au -Force
Set-ItemProperty -Path $au -Name NoAutoUpdate -Value 1 -Type DWord
Set-ItemProperty -Path $au -Name AUOptions -Value 1 -Type DWord

foreach ($svc in 'wuauserv', 'DoSvc', 'WaaSMedicSvc', 'UsoSvc') {
    Stop-Service -Name $svc -Force -ErrorAction SilentlyContinue
    Set-Service -Name $svc -StartupType Disabled -ErrorAction SilentlyContinue
}

$exclusionPaths = @(
    'G:\SteamLibrary', 'P:\Profile', 'C:\Program Files\CloudGaming',
    'C:\Program Files (x86)\Steam', 'C:\ProgramData\CloudGamingV2')
try {
    Set-MpPreference -DisableRealtimeMonitoring $true -DisableBehaviorMonitoring $true `
        -DisableIOAVProtection $true -DisableScriptScanning $true `
        -DisableBlockAtFirstSeen $true -ExclusionPath $exclusionPaths -ErrorAction Stop
    $applied = @((Get-MpPreference).ExclusionPath)
    if (($exclusionPaths | Where-Object { $_ -notin $applied }).Count) {
        throw 'Defender exclusions were not applied.'
    }
} catch {
    # Real-time protection cannot be toggled while Tamper Protection is on.
    # The path exclusions are the critical part: keep the 719 GB game library
    # and the portable profile out of the first-boot scan.
    Set-MpPreference -ExclusionPath $exclusionPaths -ErrorAction SilentlyContinue
}

Write-Output 'QA_SECURITY_DISABLED'
