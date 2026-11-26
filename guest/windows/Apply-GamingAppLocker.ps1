# Apply a reviewed AppLocker policy to a disposable Windows staging image.
# A trusted administrator supplies the policy and provisions the local account.
#Requires -RunAsAdministrator
param(
    [Parameter(Mandatory)][string]$PolicyPath,
    [Parameter(Mandatory)][string]$ExpectedSha256,
    [Parameter(Mandatory)][string]$GamingUser
)
$ErrorActionPreference = 'Stop'
$path = (Resolve-Path -LiteralPath $PolicyPath).Path
if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $ExpectedSha256) {
    throw 'AppLocker policy checksum mismatch.'
}
$user = Get-LocalUser -Name $GamingUser
$admins = Get-LocalGroup -SID 'S-1-5-32-544'
if (-not $user.Enabled -or (Get-LocalGroupMember -Group $admins.Name | Where-Object SID -eq $user.SID)) {
    throw 'An enabled standard local gaming account is required.'
}
[xml]$policy = Get-Content -LiteralPath $path -Raw
foreach ($type in @('Exe', 'Script', 'Msi', 'Dll', 'Appx')) {
    $collection = @($policy.AppLockerPolicy.RuleCollection | Where-Object Type -eq $type)
    if ($collection.Count -ne 1 -or $collection[0].EnforcementMode -ne 'Enabled' -or
            -not ($collection[0].ChildNodes | Where-Object { $_.Action -eq 'Allow' })) {
        throw "The reviewed policy must enforce a populated $type collection."
    }
}
Set-Service AppIDSvc -StartupType Automatic
Start-Service AppIDSvc
Set-AppLockerPolicy -XmlPolicy $path
[xml]$effective = Get-AppLockerPolicy -Effective -Xml
foreach ($type in @('Exe', 'Script', 'Msi', 'Dll', 'Appx')) {
    $collection = @($effective.AppLockerPolicy.RuleCollection | Where-Object Type -eq $type)
    if ($collection.Count -ne 1 -or $collection[0].EnforcementMode -ne 'Enabled') {
        throw "Effective enforcement missing for $type."
    }
}
