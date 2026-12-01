# Check the Windows tasks and loopback readiness or pause/resume during maintenance.
[CmdletBinding()]
param([ValidateSet('Status', 'Start', 'Stop', 'Restart')][string]$Action = 'Status')

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'lifecycle.ps1')

if ($Action -ne 'Status') {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Open Windows PowerShell as administrator for this action.'
    }
    $lock = Open-DeploymentLock
    try {
        Restore-Deployment
        if (-not (Get-ManagedTask $appTask)) { throw 'The pipeline task is not registered.' }
        if ($Action -in @('Stop', 'Restart')) { Stop-Deployment }
        if ($Action -eq 'Stop') { return }
        if (Test-Path -LiteralPath $stopFile) { Remove-Item -LiteralPath $stopFile }
        $app = Get-ManagedTask $appTask
        $proxy = Get-ManagedTask $proxyTask
        try {
            $app | Enable-ScheduledTask | Out-Null
            $app | Start-ScheduledTask
            Wait-DeploymentReady
            if ($proxy) {
                $proxy | Enable-ScheduledTask | Out-Null
                $proxy | Start-ScheduledTask
                Wait-DeploymentReady -Proxy
                $rule = Get-ManagedFirewall
                if ($rule) { $rule | Enable-NetFirewallRule | Out-Null }
            }
        } catch {
            Stop-Deployment
            throw
        }
    } finally { $lock.Dispose() }
}

foreach ($name in @($appTask, $proxyTask)) {
    $task = Get-ManagedTask $name
    if ($task) {
        $task | Select-Object TaskName, State
        $task | Get-ScheduledTaskInfo | Select-Object LastRunTime, LastTaskResult
    }
}
try {
    Invoke-RestMethod -Uri 'http://127.0.0.1:8000/ready' -TimeoutSec 5
} catch {
    Write-Warning 'The local readiness endpoint is unavailable.'
}
