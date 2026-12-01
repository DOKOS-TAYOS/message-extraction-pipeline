#Requires -RunAsAdministrator
# Stops future automatic execution and closes the dedicated firewall rule.
# Intentionally preserves both the installed code and all configuration/data.
[CmdletBinding(SupportsShouldProcess)]
param()

$ErrorActionPreference = 'Stop'
foreach ($name in @('MEP-Caddy', 'MEP-Application')) {
    if ((Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) -and
        $PSCmdlet.ShouldProcess($name, 'Stop and unregister scheduled task')) {
        Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
    }
}
if ((Get-NetFirewallRule -Name 'MEP-Caddy-Inbound' -ErrorAction SilentlyContinue) -and
    $PSCmdlet.ShouldProcess('MEP-Caddy-Inbound', 'Remove firewall rule')) {
    Remove-NetFirewallRule -Name 'MEP-Caddy-Inbound'
}
Write-Host 'No application files, configuration, or orders have been deleted.'
