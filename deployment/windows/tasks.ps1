# Reusable startup task registration. Call only from an elevated installer.
function Register-LocalApplicationTask {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Executable,
        [Parameter(Mandatory)][string]$Arguments,
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [string]$ServiceSid = 'S-1-5-19',
        [int]$RestartCount = 3
    )

    $action = New-ScheduledTaskAction -Execute $Executable -Argument $Arguments -WorkingDirectory $WorkingDirectory
    $principal = New-ScheduledTaskPrincipal -UserId $ServiceSid -LogonType ServiceAccount -RunLevel Limited
    $options = @{
        StartWhenAvailable = $true
        AllowStartIfOnBatteries = $true
        DontStopIfGoingOnBatteries = $true
        MultipleInstances = 'IgnoreNew'
        ExecutionTimeLimit = [TimeSpan]::Zero
    }
    if ($RestartCount) {
        $options.RestartCount = $RestartCount
        $options.RestartInterval = New-TimeSpan -Minutes 1
    }
    $settings = New-ScheduledTaskSettingsSet @options
    Register-ScheduledTask -TaskName $Name -Action $action -Trigger (New-ScheduledTaskTrigger -AtStartup) `
        -Principal $principal -Settings $settings | Out-Null
}

function Wait-LocalTaskExit {
    param([string]$Name, [int]$Seconds)
    $scheduler = New-Object -ComObject 'Schedule.Service'
    $scheduler.Connect()
    $task = $scheduler.GetFolder('\').GetTask($Name)
    $clock = [Diagnostics.Stopwatch]::StartNew()
    do {
        # A disabled task can still have running instances. Query Task Scheduler directly.
        if ($task.GetInstances(0).Count -eq 0) { return }
        Start-Sleep -Milliseconds 500
    } while ($clock.Elapsed.TotalSeconds -lt $Seconds)
    throw "Task $Name is still running. Inspect its logs before retrying."
}
