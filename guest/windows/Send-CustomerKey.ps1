param([Parameter(Mandatory)][ValidateRange(1,255)][int]$VirtualKey)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($identity.Name -notmatch '\\pcg-[a-z0-9]{1,16}$' -or
    (Get-Process -Id $PID).SessionId -eq 0 -or
    $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Only the limited interactive customer seat may send keys.'
}
Add-Type -Path (Join-Path $PSScriptRoot 'QAPilotSendInput.cs')
[void][QAPilotInput]::Keyboard($VirtualKey, $true)
Start-Sleep -Milliseconds 90
[void][QAPilotInput]::Keyboard($VirtualKey, $false)
'CUSTOMER_KEY_SENT'
