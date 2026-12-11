param([Parameter(Mandatory)][string]$ButtonPattern)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($identity.Name -notmatch '\\pcg-[a-z0-9]{1,16}$' -or
    (Get-Process -Id $PID).SessionId -eq 0 -or
    $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Only the limited interactive customer seat may click a dialog.'
}
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root = [Windows.Automation.AutomationElement]::RootElement
$buttons = $root.FindAll([Windows.Automation.TreeScope]::Descendants,
    [Windows.Automation.PropertyCondition]::new(
        [Windows.Automation.AutomationElement]::ControlTypeProperty,
        [Windows.Automation.ControlType]::Button))
$clicked = $false
foreach ($button in $buttons) {
    $name = $button.Current.Name
    if ([string]::IsNullOrWhiteSpace($name) -or $button.Current.IsOffscreen) { continue }
    if ($name -imatch $ButtonPattern) {
        try {
            $invoke = $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern)
            if ($invoke) { $invoke.Invoke(); $clicked = $true; break }
        } catch {}
    }
}
if ($clicked) { 'CUSTOMER_DIALOG_CLICKED' } else { 'CUSTOMER_DIALOG_NOT_FOUND' }
