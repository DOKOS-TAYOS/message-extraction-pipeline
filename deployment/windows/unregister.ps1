#Requires -Version 5.1
#Requires -RunAsAdministrator
[CmdletBinding(SupportsShouldProcess)]
param([switch]$RemoveProgram)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'lifecycle.ps1')
if (-not $PSCmdlet.ShouldProcess('Message Extraction Pipeline', 'Stop and unregister tasks and remove the firewall rule')) {
    return
}
if (-not (Test-Path -LiteralPath $install)) { return }
$lock = Open-DeploymentLock
try {
    Stop-Deployment
    Remove-DeploymentTasks
    Set-DeploymentFirewall
    if ($RemoveProgram) {
        foreach ($slot in $slots) { Remove-ReleaseSlot $slot }
        Remove-LegacyProgram
    }
    # Uninstall explicitly abandons any pending deployment instead of re-enabling it.
    if (Test-Path -LiteralPath $journal) { Remove-Item -LiteralPath $journal }
} finally {
    $lock.Dispose()
}
Write-Host "Configuration and orders are preserved at $state."
