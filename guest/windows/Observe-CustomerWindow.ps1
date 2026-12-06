param([ValidateSet(1091500,1174180,990080,271590,3240220,730,570,2357570,578080,236390,230410)][int]$AppId = 3240220)
$ErrorActionPreference = 'Stop'
try {
    . (Join-Path $PSScriptRoot 'Get-CustomerStreamWindow.ps1')
    if (Get-CustomerStreamWindow -Stage game -Focus -AppId $AppId) { exit 10 }
    $target = Get-CustomerStreamWindow -Stage auth -Focus -AppId $AppId
    if ($target.Agreement) { exit 14 }
    if ($target -and $target.Process.ProcessName -eq 'SocialClubHelper') { exit 15 }
    if ($target) { exit 11 }
    exit 12
} catch {
    exit 13
}
