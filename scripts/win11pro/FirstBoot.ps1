#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'
$log = 'C:\ProgramData\CloudGaming-win11pro-bootstrap.log'
Start-Transcript -LiteralPath $log -Force
try {
    & powercfg.exe /setactive SCHEME_MIN
    & powercfg.exe /change monitor-timeout-ac 0
    & powercfg.exe /change standby-timeout-ac 0
    & powercfg.exe /change hibernate-timeout-ac 0

    Set-TimeZone -Id 'UTC'
    $update = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
    New-Item -Path $update -Force | Out-Null
    Set-ItemProperty -Path $update -Name NoAutoRebootWithLoggedOnUsers -Type DWord -Value 1

    $customer = 'C:\Program Files\CloudGaming\Customer'
    $programData = 'C:\ProgramData\CloudGamingV2'
    New-Item -ItemType Directory -Path $customer,$programData -Force | Out-Null

    $buildVolume = Get-Volume -FileSystemLabel 'PCGBUILD' -ErrorAction Stop |
        Select-Object -First 1
    $buildRoot = $buildVolume.DriveLetter + ':\'
    Copy-Item -Path (Join-Path $buildRoot 'guest\windows\*') -Destination $customer -Recurse -Force
    Copy-Item -Path (Join-Path $buildRoot 'packages') `
        -Destination (Join-Path $programData 'Packages') -Recurse -Force

    $virtioVolume = Get-Volume | Where-Object {
        $_.FileSystemLabel -like 'virtio-win-*'
    } | Select-Object -First 1
    if ($virtioVolume) {
        $virtioRoot = $virtioVolume.DriveLetter + ':\'
        $guestTools = Join-Path $virtioRoot 'virtio-win-guest-tools.exe'
        $process = Start-Process -FilePath $guestTools -ArgumentList @(
            '/quiet', '/norestart'
        ) -Wait -PassThru
        if ($process.ExitCode -notin @(0, 3010)) {
            throw "VirtIO guest tools failed: $($process.ExitCode)"
        }
    } else {
        throw 'The signed VirtIO media is unavailable.'
    }

    $manifest = Join-Path $buildRoot 'packages\packages.json'
    $packageInstaller = Join-Path $customer 'Install-QAGamingPackages.ps1'
    & $packageInstaller -PackageDirectory (Join-Path $buildRoot 'packages') `
        -ManifestPath $manifest `
        -ManifestSha256 '__PACKAGE_MANIFEST_SHA256__' `
        -Include @(
            'VC_redist.x64.exe',
            'SteamSetup.exe',
            'Sunshine-Windows-AMD64-installer.msi',
            'gstreamer-1.0-msvc-x86_64-1.28.9.exe'
        )

    $cleanup = Get-AppxPackage -AllUsers | Where-Object {
        $_.Name -in @(
            'Clipchamp.Clipchamp',
            'Microsoft.BingNews',
            'Microsoft.BingWeather',
            'Microsoft.GamingApp',
            'Microsoft.GetHelp',
            'Microsoft.Getstarted',
            'Microsoft.MicrosoftOfficeHub',
            'Microsoft.MicrosoftSolitaireCollection',
            'Microsoft.People',
            'Microsoft.PowerAutomateDesktop',
            'Microsoft.Todos',
            'Microsoft.WindowsFeedbackHub',
            'MicrosoftWindows.Client.WebExperience'
        )
    }
    foreach ($app in $cleanup) {
        Remove-AppxPackage -Package $app.PackageFullName -AllUsers -ErrorAction SilentlyContinue
    }

    Set-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' `
        -Name EnableLUA -Type DWord -Value 1
    Set-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' `
        -Name ConsentPromptBehaviorAdmin -Type DWord -Value 5
    Set-ItemProperty -Path 'HKLM:\System\CurrentControlSet\Control\Terminal Server' `
        -Name fDenyTSConnections -Type DWord -Value 1

    $marker = Join-Path $programData 'windows-11-pro-bootstrap.ready'
    Set-Content -LiteralPath $marker -Value 'WINDOWS_11_PRO_BOOTSTRAP_READY' -Encoding Ascii
} catch {
    $_ | Out-String | Add-Content -LiteralPath $log
    Set-Content -LiteralPath 'C:\ProgramData\CloudGaming-win11pro-bootstrap.failure' `
        -Value $_.Exception.ToString() -Encoding UTF8
} finally {
    Stop-Transcript
    & shutdown.exe /s /t 15 /f
}
