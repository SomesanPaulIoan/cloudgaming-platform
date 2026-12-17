#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$SourceUser,
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$TargetUser,
    [switch]$PortableTarget,
    [switch]$DeveloperTarget,
    [switch]$DeveloperSource
)
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18' -or
        $SourceUser -eq $TargetUser) {
    throw 'Expected a LocalSystem switch between distinct seat accounts'
}
if ($DeveloperTarget -and $TargetUser -ne 'pcg-dev') {
    throw 'Developer console switch is reserved for pcg-dev'
}
if ($DeveloperSource -and $SourceUser -ne 'pcg-dev') {
    throw 'Developer console source is reserved for pcg-dev'
}
$source = Get-LocalUser -Name $SourceUser
$target = Get-LocalUser -Name $TargetUser
$administrators = @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)
if (!$source.Enabled -or !$target.Enabled) {
    throw 'The console switch requires enabled users'
}
if ($DeveloperSource) {
    if ($source.SID -notin $administrators) {
        throw 'The developer source must be a local administrator'
    }
} elseif ($source.SID -in $administrators) {
    throw 'The console switch requires a limited source user'
}
if ($DeveloperTarget) {
    if ($target.SID -notin $administrators) {
        throw 'The developer target must be a local administrator'
    }
} elseif ($target.SID -in $administrators) {
    throw 'The console switch requires enabled limited users'
}
$sourceHive = "Registry::HKEY_USERS\$($source.SID.Value)"
$targetHive = "Registry::HKEY_USERS\$($target.SID.Value)"
$winlogon = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
$armed = Get-ItemProperty -LiteralPath $winlogon
if ($armed.AutoAdminLogon -ne '1' -or $armed.DefaultUserName -cne $TargetUser -or
        $armed.DefaultDomainName -ne $env:COMPUTERNAME -or $armed.DefaultPassword) {
    throw 'The expected local target has not been armed for a one-time console switch'
}
if (!('CustomerConsole' -as [type])) { Add-Type -Path (Join-Path $PSScriptRoot 'CustomerConsole.cs') }
$targetOwned = if ($DeveloperTarget) {
    [CustomerConsole]::IsDeveloperOwnedBy($target.SID.Value)
} else {
    [CustomerConsole]::IsOwnedBy($target.SID.Value)
}
$sourceOwned = if ($DeveloperSource) {
    [CustomerConsole]::IsDeveloperOwnedBy($source.SID.Value)
} else {
    [CustomerConsole]::IsOwnedBy($source.SID.Value)
}
if (!$sourceOwned -or $targetOwned -or (Test-Path $targetHive)) {
    throw 'Unexpected current Windows console owner'
}
if ($PortableTarget) {
    $key = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$($target.SID.Value)"
    if ((Get-ItemProperty -LiteralPath $key -Name ProfileImagePath).ProfileImagePath -ne 'P:\Profile\Windows') {
        throw 'The target Windows profile is not on the attached volume'
    }
}
try {
    Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '1'
    if ($DeveloperSource) {
        [CustomerConsole]::LogoffIfOwnedAny($source.SID.Value)
    } else {
        [CustomerConsole]::LogoffIfOwned($source.SID.Value)
    }
    $deadline = [Diagnostics.Stopwatch]::StartNew()
    $tokenError = $null
    while ($deadline.Elapsed.TotalSeconds -lt 300) {
        $targetActive = if ($DeveloperTarget) {
            [CustomerConsole]::IsDeveloperOwnedBy($target.SID.Value)
        } else {
            [CustomerConsole]::IsOwnedBy($target.SID.Value)
        }
        if ($targetActive -and (Test-Path $targetHive) -and
                !(Test-Path $sourceHive)) {
            if ($PortableTarget) {
                $profile = Get-CimInstance Win32_UserProfile -Filter "SID='$($target.SID.Value)'"
                if (!$profile.Loaded -or $profile.LocalPath -ne 'P:\Profile\Windows' -or ($profile.Status -band 1)) {
                    throw 'Target did not load the expected Windows profile'
                }
            } elseif ($DeveloperTarget) {
                $profile = Get-CimInstance Win32_UserProfile -Filter "SID='$($target.SID.Value)'"
                $expected = Join-Path (Join-Path $env:SystemDrive 'Users') $TargetUser
                if (!$profile.Loaded -or $profile.LocalPath -ne $expected -or ($profile.Status -band 1)) {
                    throw 'Developer target did not load its native Windows profile'
                }
            }
            'PORTABLE_CONSOLE_SWITCHED'
            return
        }
        $current = if ($DeveloperTarget) {
            [CustomerConsole]::DescribeConsoleAny($target.SID.Value)
        } else {
            [CustomerConsole]::DescribeConsole($target.SID.Value)
        }
        if ($current -match 'token-error-1008') {
            if ($null -eq $tokenError) {
                $tokenError = [Diagnostics.Stopwatch]::StartNew()
            } elseif ($tokenError.Elapsed.TotalSeconds -ge 20) {
                break
            }
        } else {
            $tokenError = $null
        }
        Start-Sleep -Seconds 1
    }
    $owned = if ($DeveloperTarget) {
        [CustomerConsole]::IsDeveloperOwnedBy($target.SID.Value)
    } else {
        [CustomerConsole]::IsOwnedBy($target.SID.Value)
    }
    $targetLoaded = Test-Path $targetHive
    $sourceLoaded = Test-Path $sourceHive
    $console = if ($DeveloperTarget) {
        [CustomerConsole]::DescribeConsoleAny($target.SID.Value)
    } else {
        [CustomerConsole]::DescribeConsole($target.SID.Value)
    }
    $startup = @(Get-Process -Name winlogon,logonui,userinit,explorer,CloudExperienceHost -ErrorAction SilentlyContinue |
        ForEach-Object { "$($_.ProcessName):$($_.SessionId)" }) -join ','
    $gpsvc = (Get-Service gpsvc -ErrorAction SilentlyContinue).Status
    $policy = @(Get-WinEvent -LogName 'Microsoft-Windows-GroupPolicy/Operational' -MaxEvents 8 `
        -ErrorAction SilentlyContinue | ForEach-Object {
            $line = (($_.Message -split "`r?`n")[0] -replace '[^\x20-\x7e]', '?')
            "$($_.Id):$line"
        }) -join '|'
    # Persist a small, immediate receipt before the heavy event-log walk.
    # The host may kill this wrapper before the full diagnostic finishes, so
    # this minimal snapshot is what survives to explain the logon stall.
    try {
        $diagnostics = 'P:\Profile\CloudGamingDiagnostics'
        $null = [IO.Directory]::CreateDirectory($diagnostics)
        $recent = @(Get-WinEvent -FilterHashtable @{
                LogName = 'Microsoft-Windows-User Profile Service/Operational',
                          'Microsoft-Windows-Winlogon/Operational'
                StartTime = (Get-Date).AddMinutes(-5)
            } -MaxEvents 12 -ErrorAction SilentlyContinue | ForEach-Object {
                "$($_.ProviderName.Split('/')[-1]):$($_.Id):" +
                (($_.Message -split "`r?`n")[0] -replace '[^\x20-\x7e]', '?')
            }) -join '|'
        [IO.File]::WriteAllText(
            (Join-Path $diagnostics 'switch-error-minimal.txt'),
            "elapsed=$([math]::Round($deadline.Elapsed.TotalSeconds,1)) owned=$owned " +
            "targetHive=$targetLoaded sourceHive=$sourceLoaded console=$console " +
            "startup=$startup gpsvc=$gpsvc events=$recent",
            [Text.UTF8Encoding]::new($false))
    } catch {}
    # Keep a bounded diagnostic receipt on the portable volume. The profile
    # volume is detached after a failed switch, so this is the only durable
    # place to retain the Windows logon evidence.
    try {
        $diagnostics = 'P:\Profile\CloudGamingDiagnostics'
        $null = [IO.Directory]::CreateDirectory($diagnostics)
        $window = (Get-Date).AddMinutes(-8)
        $events = foreach ($log in @(
                'Microsoft-Windows-User Profile Service/Operational',
                'Microsoft-Windows-Winlogon/Operational',
                'Microsoft-Windows-GroupPolicy/Operational',
                'Microsoft-Windows-Shell-Core/Operational',
                'Microsoft-Windows-AppLocker/EXE and DLL',
                'Microsoft-Windows-AppModel-Runtime/Admin',
                'System',
                'Application')) {
            try {
                Get-WinEvent -FilterHashtable @{LogName=$log; StartTime=$window} `
                    -ErrorAction Stop | Select-Object -First 120 | ForEach-Object {
                        [pscustomobject]@{
                            log = $log
                            time = $_.TimeCreated.ToUniversalTime().ToString('o')
                            id = $_.Id
                            level = $_.LevelDisplayName
                            provider = $_.ProviderName
                            message = $_.Message
                        }
                    }
            } catch {
                [pscustomobject]@{
                    log = $log
                    error = $_.Exception.Message
                }
            }
        }
        $security = @()
        try {
            $security = @(Get-WinEvent -FilterHashtable @{
                    LogName='Security'; StartTime=$window; Id=4624,4625,4634,4647,4672,7001,7002
                } -ErrorAction Stop | Select-Object -First 120 | ForEach-Object {
                    [pscustomobject]@{
                        time = $_.TimeCreated.ToUniversalTime().ToString('o')
                        id = $_.Id
                        level = $_.LevelDisplayName
                        message = $_.Message
                    }
                })
        } catch {
            $security = @([pscustomobject]@{error=$_.Exception.Message})
        }
        $targetSid = $target.SID.Value
        $targetKey = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$targetSid"
        $diagnostic = [ordered]@{
            captured_at = (Get-Date).ToUniversalTime().ToString('o')
            source_user = $SourceUser
            target_user = $TargetUser
            portable_target = $PortableTarget.IsPresent
            console = $console
            target_console = $owned
            target_hive = $targetLoaded
            source_hive = $sourceLoaded
            startup = $startup
            gpsvc = $gpsvc
            winlogon = $w
            system_policy = Get-ItemProperty `
                -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' `
                -ErrorAction SilentlyContinue
            profile_list = Get-ItemProperty -LiteralPath $targetKey -ErrorAction SilentlyContinue
            user_profiles = @(Get-CimInstance Win32_UserProfile |
                Select-Object SID,LocalPath,Loaded,Special,Status,HealthStatus,RefCount,LastUseTime)
            processes = @(Get-CimInstance Win32_Process | ForEach-Object {
                $ownedBy = $null
                try {
                    $owner = Invoke-CimMethod -InputObject $_ -MethodName GetOwnerSid -ErrorAction Stop
                    if ($owner.ReturnValue -eq 0) { $ownedBy = $owner.Sid }
                } catch {}
                if ($_.SessionId -ne 0 -or $_.Name -in @(
                        'winlogon.exe','LogonUI.exe','userinit.exe','dwm.exe',
                        'SystemEventsBrokerClient.exe','FontCache.exe')) {
                    [pscustomobject]@{
                        name = $_.Name
                        pid = $_.ProcessId
                        ppid = $_.ParentProcessId
                        session = $_.SessionId
                        sid = $ownedBy
                        path = $_.ExecutablePath
                        command = $_.CommandLine
                    }
                }
            })
            events = @($events)
            security = $security
            sessions = @(& "$env:SystemRoot\System32\qwinsta.exe" |
                ForEach-Object { [string]$_ })
            wer = @(Get-ChildItem `
                -LiteralPath 'C:\ProgramData\Microsoft\Windows\WER\ReportArchive' `
                -Directory -ErrorAction SilentlyContinue |
                Sort-Object LastWriteTime -Descending | Select-Object -First 20 |
                Select-Object Name,LastWriteTime)
        }
        if (Test-Path "Registry::HKEY_USERS\$targetSid") {
            $diagnostic.target_registry = [ordered]@{
                winlogon = Get-ItemProperty `
                    -LiteralPath "Registry::HKEY_USERS\$targetSid\Software\Microsoft\Windows NT\CurrentVersion\Winlogon" `
                    -ErrorAction SilentlyContinue
                user_shell_folders = Get-ItemProperty `
                    -LiteralPath "Registry::HKEY_USERS\$targetSid\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders" `
                    -ErrorAction SilentlyContinue
                shell_folders = Get-ItemProperty `
                    -LiteralPath "Registry::HKEY_USERS\$targetSid\Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders" `
                    -ErrorAction SilentlyContinue
                environment = Get-ItemProperty `
                    -LiteralPath "Registry::HKEY_USERS\$targetSid\Environment" `
                    -ErrorAction SilentlyContinue
                volatile_environment = Get-ItemProperty `
                    -LiteralPath "Registry::HKEY_USERS\$targetSid\Volatile Environment" `
                    -ErrorAction SilentlyContinue
            }
        }
        [IO.File]::WriteAllText(
            (Join-Path $diagnostics 'console-switch-error.json'),
            ($diagnostic | ConvertTo-Json -Depth 8),
            [Text.UTF8Encoding]::new($false))
    } catch {
        # Preserve the original switch failure even when diagnostics fail.
        try {
            $failurePath = 'P:\Profile\CloudGamingDiagnostics\console-switch-error.txt'
            [IO.File]::WriteAllText(
                $failurePath,
                $_.Exception.ToString(),
                [Text.UTF8Encoding]::new($false))
        } catch {}
    }
    throw "Console switch expired (target console: $owned, target hive: $targetLoaded, source hive: $sourceLoaded, console: $console, startup: $startup, gpsvc: $gpsvc, policy: $policy)"
} finally {
    # Keep the idle mining account ready for a host or guest restart. Never
    # leave a customer account armed for automatic sign-in.
    if ($TargetUser -eq 'pcg-idle') {
        Set-ItemProperty -LiteralPath $winlogon -Name DefaultUserName -Value $TargetUser
        Set-ItemProperty -LiteralPath $winlogon -Name DefaultDomainName -Value $env:COMPUTERNAME
        Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '1'
        Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '1'
    } else {
        Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '0'
        Set-ItemProperty -LiteralPath $winlogon -Name ForceAutoLogon -Value '0'
    }
}
