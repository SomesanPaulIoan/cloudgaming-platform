# Enumerate visible UI Automation element names in the customer seat so the
# operator can identify the current official dialog without reading pixels.
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root = [Windows.Automation.AutomationElement]::RootElement
$all = $root.FindAll([Windows.Automation.TreeScope]::Descendants,
    [Windows.Automation.Condition]::TrueCondition)
$names = @()
foreach ($el in $all) {
    $name = $el.Current.Name
    $type = $el.Current.ControlType.ProgrammaticName
    if (![string]::IsNullOrWhiteSpace($name) -and !$el.Current.IsOffscreen) {
        $names += ($type + '|' + $name)
    }
}
$names | Select-Object -Unique -First 80
