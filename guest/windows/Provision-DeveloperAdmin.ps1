#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [ValidatePattern('^pcg-dev$')][string]$SeatUser = 'pcg-dev'
)
$ErrorActionPreference = 'Stop'
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne 'S-1-5-18') {
    throw 'Developer administrator provisioning requires LocalSystem.'
}
$assets = 'C:\Program Files\CloudGaming\Customer'
$enroll = Join-Path $assets 'Enable-QAPilotAutologon.ps1'
if (!(Test-Path -LiteralPath $enroll -PathType Leaf)) {
    $null = [IO.Directory]::CreateDirectory($assets)
}
$account = Get-LocalUser -Name $SeatUser -ErrorAction SilentlyContinue
if (!$account) {
    $initial = [guid]::NewGuid().ToString('N') + 'Aa9!'
    $account = New-LocalUser -Name $SeatUser `
        -Description 'CloudGaming Developer Full Access administrator' `
        -PasswordNeverExpires `
        -Password (ConvertTo-SecureString $initial -AsPlainText -Force)
    Remove-Variable initial
}
if (!$account.Enabled) {
    Enable-LocalUser -Name $SeatUser
}
$administrators = Get-LocalGroup -SID 'S-1-5-32-544'
if (!(Get-LocalGroupMember -Group $administrators |
        Where-Object { $_.SID -eq $account.SID })) {
    Add-LocalGroupMember -Group $administrators -Member $account
}
if ((Get-LocalUser -Name $SeatUser).Description -cne
        'CloudGaming Developer Full Access administrator') {
    Set-LocalUser -Name $SeatUser `
        -Description 'CloudGaming Developer Full Access administrator'
}

# This dedicated VM is never offered to commercial sessions. Disable UAC only
# here so the developer desktop and its applications receive a full admin token.
$policy = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System'
Set-ItemProperty -LiteralPath $policy -Name EnableLUA -Type DWord -Value 0
Set-ItemProperty -LiteralPath $policy -Name ConsentPromptBehaviorAdmin -Type DWord -Value 0
Set-ItemProperty -LiteralPath $policy -Name PromptOnSecureDesktop -Type DWord -Value 0
Set-ItemProperty -LiteralPath $policy -Name FilterAdministratorToken -Type DWord -Value 0

$stored = & $enroll -SeatUser $SeatUser -AllowDeveloperAdministrator `
    -GenerateCustomerPassword -EnrollPortableSeat -EnrollmentOnly
if ($stored -ne 'CUSTOMER_ACCOUNT_ENROLLED') {
    throw "Developer account enrollment failed: $stored"
}
$final = Get-LocalUser -Name $SeatUser
if (!$final.Enabled -or $final.SID -notin @((Get-LocalGroupMember -SID 'S-1-5-32-544').SID)) {
    throw 'The developer account is not an enabled local administrator.'
}
'DEVELOPER_ADMIN_READY:' + $final.SID.Value
