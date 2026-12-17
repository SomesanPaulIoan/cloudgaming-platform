#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [ValidatePattern('^pcg-dev$')][string]$SeatUser = 'pcg-dev'
)
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18') {
    throw 'Developer library preparation requires LocalSystem.'
}
$seat = Get-LocalUser -Name $SeatUser
if (!$seat.Enabled -or $seat.SID -notin @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {
    throw 'The developer administrator account is unavailable.'
}

# Steam writes its in-memory libraryfolders.vdf back to disk during startup
# and shutdown. Stop the seat's Valve-signed client before registering the
# developer disks, otherwise Steam's stale C-only view overwrites the paths
# and the installed games appear missing from its library UI.
if (@(Get-Process -Name steam -ErrorAction SilentlyContinue).Count -gt 0) {
    $steamExe = 'C:\Program Files (x86)\Steam\steam.exe'
    $runningSteam = Get-Item -LiteralPath $steamExe -Force
    $publisher = Get-AuthenticodeSignature -LiteralPath $runningSteam.FullName
    if (($runningSteam.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            $publisher.Status -ne 'Valid' -or
            $publisher.SignerCertificate.Subject -notmatch '(?:^|,\s*)(?:CN|O)=Valve\b') {
        throw 'Expected a Valve-signed Steam client before library registration.'
    }
    Add-Type -Path (Join-Path $PSScriptRoot 'CustomerConsole.cs')
    [CustomerConsole]::RunDeveloper(
        $seat.SID.Value, $runningSteam.FullName, '-shutdown', 0) | Out-Null
    for ($wait = 0; $wait -lt 15; ++$wait) {
        if (!(Get-Process -Name steam -ErrorAction SilentlyContinue)) { break }
        Start-Sleep -Seconds 1
    }
    foreach ($process in @(Get-CimInstance Win32_Process -Filter "Name='steam.exe'")) {
        if ($process.SessionId -eq 0 -or
                $process.ExecutablePath -ne $runningSteam.FullName -or
                (Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid).Sid -ne
                    $seat.SID.Value) {
            throw 'Unexpected Steam process during developer library registration.'
        }
        $target = Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue
        if (!$target) { continue }
        try { Stop-Process -InputObject $target -Force -ErrorAction Stop }
        catch { if (!$target.HasExited) { throw } }
        if (!$target.WaitForExit(3000)) {
            throw 'Steam did not exit before developer library registration.'
        }
    }
    Start-Sleep -Milliseconds 500
}

function Get-DeveloperDisk([string]$Prefix) {
    for ($attempt = 0; $attempt -lt 80; ++$attempt) {
        $matches = @(Get-Disk | Where-Object {
            !$_.IsBoot -and !$_.IsSystem -and $_.SerialNumber -and
                $_.SerialNumber.Trim().StartsWith($Prefix, [StringComparison]::OrdinalIgnoreCase)
        })
        if ($matches.Count -gt 1) {
            throw "Ambiguous developer game disk for $Prefix."
        }
        if ($matches.Count -eq 1) {
            $disk = $matches[0]
            if ($disk.BusType -ne 'NVMe' -or $disk.Model -ne 'QEMU NVMe Ctrl') {
                throw "Developer game disk $Prefix is not the approved NVMe device."
            }
            if ($disk.IsOffline) {
                Set-Disk -Number $disk.Number -IsOffline $false -ErrorAction Stop
                for ($online = 0; $online -lt 30; ++$online) {
                    $disk = Get-Disk -Number $disk.Number
                    if (!$disk.IsOffline -and $disk.OperationalStatus -eq 'Online') { break }
                    Start-Sleep -Milliseconds 250
                }
                if ($disk.IsOffline -or $disk.OperationalStatus -ne 'Online') {
                    throw "Developer game disk $Prefix did not come online."
                }
            }
            return $disk
        }
        Start-Sleep -Milliseconds 250
    }
    throw "Developer game disk $Prefix was not enumerated."
}

function Set-DeveloperDrive([string]$Prefix, [char]$Preferred) {
    $disk = Get-DeveloperDisk $Prefix
    $partition = @(Get-Partition -DiskNumber $disk.Number -ErrorAction SilentlyContinue |
        Sort-Object Size -Descending | Select-Object -First 1)
    if ($partition.Count -ne 1) {
        throw "Developer game disk $Prefix has no usable partition."
    }
    $volume = @(Get-Volume -Partition $partition[0] -ErrorAction SilentlyContinue |
        Where-Object FileSystem -eq 'NTFS')
    if ($volume.Count -ne 1) {
        throw "Developer game disk $Prefix has no NTFS volume."
    }
    $letter = $volume[0].DriveLetter
    if (!$letter) {
        $candidates = @($Preferred) + [char[]]'GHIJKLMNOPQRSTUVWXYZ'
        $chosen = $candidates | Where-Object {
            !(Get-Volume -DriveLetter $_ -ErrorAction SilentlyContinue)
        } | Select-Object -First 1
        if (!$chosen) { throw "No free drive letter for $Prefix." }
        Set-Partition -InputObject $partition[0] -NewDriveLetter $chosen -ErrorAction Stop
        Start-Sleep -Milliseconds 500
        $volume = @(Get-Partition -DriveLetter $chosen | Get-Volume -ErrorAction SilentlyContinue)
        if ($volume.Count -ne 1) {
            throw "Could not mount developer library $Prefix."
        }
        $letter = $chosen
    }
    $library = "${letter}:\SteamLibrary"
    if (Test-Path -LiteralPath $library -PathType Container) {
        & icacls.exe $library /grant ('*' + $seat.SID.Value + ':(OI)(CI)M') | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Could not grant the developer account access to $library."
        }
    }
    [pscustomobject]@{
        prefix = $Prefix
        drive = [string]$letter
        library = $library
        exists = Test-Path -LiteralPath $library -PathType Container
    }
}

$gta = Set-DeveloperDrive 'pcg-gta' 'G'
$games = Set-DeveloperDrive 'pcg-games' 'H'
$cs2 = Set-DeveloperDrive 'pcg-cs2' 'I'

$gtaExe = Join-Path $gta.library 'steamapps\common\Grand Theft Auto V Enhanced\GTA5_Enhanced.exe'
$cs2Exe = Join-Path $cs2.library 'steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe'
if (!(Test-Path -LiteralPath $gtaExe -PathType Leaf)) {
    throw 'GTA V Enhanced is not visible in the attached developer library.'
}
if (!(Test-Path -LiteralPath $cs2Exe -PathType Leaf)) {
    throw 'Counter-Strike 2 is not visible in the attached developer library.'
}

$steam = 'C:\Program Files (x86)\Steam'
$steamApps = Join-Path $steam 'steamapps'
$null = [IO.Directory]::CreateDirectory($steamApps)
$libraries = @(
    [pscustomobject]@{ path = $steam; apps = @() },
    $gta, $games, $cs2
)
$lines = [Collections.Generic.List[string]]::new()
$lines.Add('"libraryfolders"')
$lines.Add('{')
$index = 0
foreach ($library in $libraries) {
    $folder = if ($library.path -like '*\Steam') { $library.path } else { $library.library }
    if (!$folder -or !(Test-Path -LiteralPath $folder -PathType Container)) { continue }
    $apps = @()
    foreach ($manifest in @(Get-ChildItem -LiteralPath (Join-Path $folder 'steamapps') `
            -Filter 'appmanifest_*.acf' -File -ErrorAction SilentlyContinue)) {
        if ($manifest.Name -match '^appmanifest_([0-9]{1,10})\.acf$') {
            $apps += $Matches[1]
        }
    }
    $escaped = $folder.Replace('\', '\\')
    $lines.Add("    `"$index`"")
    $lines.Add('    {')
    $lines.Add("        `"path`" `"$escaped`"")
        $lines.Add('        "apps"')
    $lines.Add('        {')
    foreach ($app in ($apps | Sort-Object -Unique)) {
        $lines.Add("            `"$app`" `"0`"")
    }
    $lines.Add('        }')
    $lines.Add('    }')
    ++$index
}
$lines.Add('}')
$target = Join-Path $steamApps 'libraryfolders.vdf'
$temporary = $target + '.pcg-developer'
[IO.File]::WriteAllLines($temporary, $lines, [Text.UTF8Encoding]::new($false))
if ([IO.File]::Exists($target)) {
    [IO.File]::Replace($temporary, $target, [NullString]::Value)
} else {
    [IO.File]::Move($temporary, $target)
}

@{
    gta = $gta
    games = $games
    cs2 = $cs2
    steam = $steam
} | ConvertTo-Json -Compress -Depth 5
