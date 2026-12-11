# Accept the official Steam or Rockstar EULA dialog on the isolated customer
# seat. Runs only in the limited interactive session, never as SYSTEM.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($identity.Name -notmatch '\\pcg-[a-z0-9]{1,16}$' -or
    (Get-Process -Id $PID).SessionId -eq 0 -or
    $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Only the limited interactive customer seat may accept a EULA.'
}

Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type -Path (Join-Path $PSScriptRoot 'QAPilotSendInput.cs')

$acceptNames = @(
    'I Agree', 'I agree', 'Agree', 'Accept', 'Accept and Continue',
    'Continue', 'Acceptă', 'Sunt de acord', 'De acord', 'Confirm'
)
$buttons = [Windows.Automation.AutomationElement]::RootElement.FindAll(
    [Windows.Automation.TreeScope]::Descendants,
    [Windows.Automation.PropertyCondition]::new(
        [Windows.Automation.AutomationElement]::ControlTypeProperty,
        [Windows.Automation.ControlType]::Button))

$clicked = $false
foreach ($button in $buttons) {
    if ($clicked) { break }
    $name = $button.Current.Name
    if ([string]::IsNullOrWhiteSpace($name) -or $button.Current.IsOffscreen) { continue }
    foreach ($candidate in $acceptNames) {
        if ($name -eq $candidate -or $name -imatch "\b$([regex]::Escape($candidate))\b") {
            try {
                $invoke = $button.GetCurrentPattern(
                    [Windows.Automation.InvokePattern]::Pattern)
                if ($invoke) {
                    $invoke.Invoke()
                    $clicked = $true
                    break
                }
            } catch {
                # Fall back to the next matching button.
            }
        }
    }
}

if (!$clicked) {
    # Fallback: focus the foreground window and press Enter. Some CEF dialogs
    # do not expose the button through UI Automation.
    $front = [QAPilotInput]::VisibleWindows((Get-Process -Id $PID).Id)
    $window = [IntPtr]::Zero
    foreach ($handle in @((Get-Process -Name steamwebhelper -ErrorAction SilentlyContinue).Id |
            ForEach-Object { [QAPilotInput]::VisibleWindows($_) })) {
        $window = $handle
        break
    }
    if ($window -eq [IntPtr]::Zero) {
        foreach ($handle in @((Get-Process -Name Launcher -ErrorAction SilentlyContinue).Id |
                ForEach-Object { [QAPilotInput]::VisibleWindows($_) })) {
            $window = $handle
            break
        }
    }
    if ($window -ne [IntPtr]::Zero -and
            [QAPilotInput]::TryFocusVerifiedWindow($window, (Get-Process -Id $PID).Id)) {
        [void][QAPilotInput]::Keyboard(13, $true)
        Start-Sleep -Milliseconds 80
        [void][QAPilotInput]::Keyboard(13, $false)
        $clicked = $true
    }
}

if ($clicked) { 'CUSTOMER_EULA_ACCEPTED' } else { 'CUSTOMER_EULA_NOT_FOUND' }
