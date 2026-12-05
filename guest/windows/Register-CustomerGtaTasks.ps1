[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^pcg-[a-z0-9]{1,16}$')][string]$SeatUser,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$BundleIdentity
)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run task provisioning from the trusted Windows image builder.'
}
$seat = Get-LocalUser -Name $SeatUser
if (!$seat.Enabled -or $seat.SID -in @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {
    throw 'Expected a dedicated, enabled, standard Windows account.'
}
$root = 'C:\Program Files\CloudGaming\Customer'
for ($path = $root; $path; $path = [IO.Path]::GetDirectoryName($path)) {
    if ((Test-Path -LiteralPath $path) -and
        ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected customer program path.'
    }
}
$null = [IO.Directory]::CreateDirectory($root)
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetAccessRuleProtection($true, $false)
foreach ($id in @('S-1-5-18', 'S-1-5-32-544', $seat.SID.Value)) {
    $sid = [Security.Principal.SecurityIdentifier]::new($id)
    $access = if ($id -eq $seat.SID.Value) { 'ReadAndExecute' } else { 'FullControl' }
    $rule = [Security.AccessControl.FileSystemAccessRule]::new(
        $sid, $access, 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}
Set-Acl -LiteralPath $root -AclObject $acl
$files = @('Control-CustomerGta.ps1', 'Start-QAGame.ps1', 'Get-QAGameImage.ps1',
           'Get-CustomerStreamWindow.ps1', 'Observe-CustomerWindow.ps1', 'QAPilotSendInput.cs',
           'PilotGst.cs', 'CustomerConsole.cs', 'Test-QAWebRtc.ps1', 'Run-QAPilotInput.ps1', 'Test-QAGraphics.ps1')
foreach ($file in $files) {
    $destination = Join-Path $root $file
    $source = Join-Path $PSScriptRoot $file
    $sourceItem = Get-Item -LiteralPath $source -Force
    if ($sourceItem.PSIsContainer -or
        ($sourceItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected customer script source.'
    }
    $sourceHash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash
    $replace = $true
    if (Test-Path -LiteralPath $destination) {
        $existing = Get-Item -LiteralPath $destination -Force
        if ($existing.PSIsContainer -or
            ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Unexpected installed customer script.'
        }
        $replace = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash -ne $sourceHash
    }
    if ($replace) {
        $pending = Join-Path $root ($file + '.new-' + [Guid]::NewGuid().ToString('N'))
        try {
            Copy-Item -LiteralPath $source -Destination $pending
            if ((Get-FileHash -LiteralPath $pending -Algorithm SHA256).Hash -ne $sourceHash) {
                throw 'Staged customer script failed verification.'
            }
            if (Test-Path -LiteralPath $destination) {
                [IO.File]::Replace($pending, $destination, $null)
            } else {
                [IO.File]::Move($pending, $destination)
            }
        } finally {
            if (Test-Path -LiteralPath $pending) {
                Remove-Item -LiteralPath $pending -Force
            }
        }
    }
}
$captureSource = Join-Path $root 'PilotGst.cs'
$captureHash = (Get-FileHash -LiteralPath $captureSource -Algorithm SHA256).Hash.ToLowerInvariant()
$captureAssembly = Join-Path $root ('PilotGst-' + $captureHash + '.dll')
if (!(Test-Path -LiteralPath $captureAssembly -PathType Leaf)) {
    $pendingAssembly = $captureAssembly + '.new-' + [Guid]::NewGuid().ToString('N')
    try {
        Add-Type -Path $captureSource -OutputAssembly $pendingAssembly -OutputType Library
        Move-Item -LiteralPath $pendingAssembly -Destination $captureAssembly
    } finally {
        if (Test-Path -LiteralPath $pendingAssembly) {
            Remove-Item -LiteralPath $pendingAssembly -Force
        }
    }
}
$service = New-Object -ComObject 'Schedule.Service'
$service.Connect()
$folder = $service.GetFolder('\')
foreach ($part in @('CloudGaming','Customer')) {
    try { $folder = $folder.GetFolder($part) }
    catch {
        $cause = $_.Exception
        while ($cause.InnerException) { $cause = $cause.InnerException }
        if ($cause.HResult -ne -2147024894) { throw }
        $folder = $folder.CreateFolder($part)
    }
}
$taskPath = '\CloudGaming\Customer\'
$taskPrincipal = New-ScheduledTaskPrincipal -UserId $seat.SID.Value -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
foreach ($operation in @('Start','Stop')) {
    $arguments = '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' + $root + '\Control-CustomerGta.ps1" -Operation ' + $operation
    $action = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument $arguments
    Register-ScheduledTask -TaskPath $taskPath -TaskName ($operation + 'Gta') -Principal $taskPrincipal `
        -Settings $settings -Action $action -Force | Out-Null
}

$observe = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + $root + '\Observe-CustomerWindow.ps1"'
$action = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument $observe
Register-ScheduledTask -TaskPath $taskPath -TaskName 'ObserveWindow' -Principal $taskPrincipal `
    -Settings $settings -Action $action -Force | Out-Null
$marker = Join-Path $root ('tasks-' + $BundleIdentity + '.sha256')
[IO.File]::WriteAllText($marker, $BundleIdentity + "`n", [Text.UTF8Encoding]::new($false))
'CUSTOMER_TASKS_READY'
