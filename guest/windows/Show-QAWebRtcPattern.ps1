# Runs in the interactive QA user's session. Never used in a customer session.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^http://10\.0\.2\.2:18751/[a-zA-Z0-9_-]{32}/whip$')]
    [string]$Endpoint
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$form = [Windows.Forms.Form]::new()
$form.Text = 'CloudGaming WGC test pattern'
$form.Width = 1024
$form.Height = 768
$form.StartPosition = 'CenterScreen'
$form.BackColor = [Drawing.Color]::FromArgb(26, 46, 80)
$label = [Windows.Forms.Label]::new()
$label.Font = [Drawing.Font]::new('Segoe UI', 30)
$label.ForeColor = [Drawing.Color]::White
$label.AutoSize = $true
$form.Controls.Add($label)
$timer = [Windows.Forms.Timer]::new()
$timer.Interval = 16
$clock = [Diagnostics.Stopwatch]::StartNew()
$timer.Add_Tick({
    $label.Text = "CloudGaming WGC " + $clock.ElapsedMilliseconds
    $label.Left = [int](20 + 200 * (1 + [Math]::Sin($clock.Elapsed.TotalSeconds * 2)))
    $label.Top = 300
    if ($clock.Elapsed.TotalSeconds -gt 100 -or ($process -and $process.HasExited)) { $form.Close() }
})
$form.Add_Shown({
    $sender = Join-Path $PSScriptRoot 'Test-QAWebRtc.ps1'
    $errorLog = Join-Path $env:TEMP 'cloudgaming-wgc-outer.stderr'
    $script:process = Start-Process "$PSHOME\powershell.exe" -WindowStyle Hidden -PassThru -RedirectStandardError $errorLog -ArgumentList @(
        '-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned','-File',('"{0}"' -f $sender),
        '-Endpoint',$Endpoint,'-PatternWindowPid',$PID)
    $null = $process.Handle
    $timer.Start()
})
try {
    [void]$form.ShowDialog()
    if ($process -and $process.HasExited) { exit $process.ExitCode }
}
finally {
    $timer.Dispose()
    if ($process -and -not $process.HasExited) {
        $null = $process.WaitForExit(5000)
        if (-not $process.HasExited) { Stop-Process -InputObject $process -Force }
    }
    $form.Dispose()
}
