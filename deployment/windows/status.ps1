# Show local status without reading credentials or customer data.
$ErrorActionPreference = 'Stop'
foreach ($name in @('MEP-Application', 'MEP-Caddy')) {
    $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($task) {
        $task | Select-Object TaskName, State
        Get-ScheduledTaskInfo -TaskName $name | Select-Object LastRunTime, LastTaskResult
    }
}
try {
    Invoke-RestMethod -Uri 'http://127.0.0.1:8000/ready' -TimeoutSec 5
} catch {
    Write-Warning 'The local readiness endpoint is unavailable.'
}
