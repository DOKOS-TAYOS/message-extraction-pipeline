# Shared lifecycle for the native installation and its uninstaller.
. (Join-Path $PSScriptRoot 'tasks.ps1')

$install = Join-Path $env:ProgramFiles 'MessageExtractionPipeline'
$state = Join-Path $env:ProgramData 'MessageExtractionPipeline'
$appTask = 'MEP-Application'
$proxyTask = 'MEP-Caddy'
$firewall = 'MEP-Caddy-Inbound'
$stopFile = Join-Path $state 'stop.request'
$journal = Join-Path $install 'pending-update.json'
$marker = Join-Path $state 'deployment-state'
$slots = @('release-a', 'release-b')

function Invoke-Checked {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed (exit $LASTEXITCODE): $Executable"
    }
}

function Assert-OfficialPython {
    param([string]$Executable)
    $signature = Get-AuthenticodeSignature -LiteralPath $Executable
    if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.Subject -notmatch 'CN=Python Software Foundation(?:,|$)') {
        throw 'The bundled Python does not have a valid Python Software Foundation signature.'
    }
}

function Assert-RealDirectory {
    param([string]$Path)
    if (Test-Path -LiteralPath $Path) {
        $entry = Get-Item -LiteralPath $Path -Force
        if (-not $entry.PSIsContainer -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Expected a normal directory: $Path"
        }
    }
}

function Set-InstallAcl {
    param([string]$Path, [string]$AppAccess = '', [string]$ProxyAccess = '')
    $grants = @('*S-1-5-18:(OI)(CI)F', '*S-1-5-32-544:(OI)(CI)F')
    if ($AppAccess) { $grants += "*S-1-5-19:(OI)(CI)$AppAccess" }
    if ($ProxyAccess) { $grants += "*S-1-5-20:(OI)(CI)$ProxyAccess" }
    Invoke-Checked 'icacls.exe' (@($Path, '/inheritance:r', '/grant:r') + $grants)
}

function Initialize-PrivateState {
    if (-not (Test-Path -LiteralPath $state)) {
        $security = New-Object Security.AccessControl.DirectorySecurity
        $security.SetAccessRuleProtection($true, $false)
        $admin = [Security.Principal.SecurityIdentifier]'S-1-5-32-544'
        $security.SetOwner($admin)
        foreach ($sid in @('S-1-5-18', 'S-1-5-32-544', 'S-1-5-19')) {
            $access = if ($sid -eq 'S-1-5-19') { 'ReadAndExecute' } else { 'FullControl' }
            $security.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
                [Security.Principal.SecurityIdentifier]$sid, $access, 'ContainerInherit,ObjectInherit', 'None', 'Allow'))
        }
        [IO.Directory]::CreateDirectory($state, $security) | Out-Null
    }
    Assert-RealDirectory $state
    $owner = (Get-Acl -LiteralPath $state).GetOwner([Security.Principal.SecurityIdentifier]).Value
    if ($owner -notin @('S-1-5-18', 'S-1-5-32-544', [Security.Principal.WindowsIdentity]::GetCurrent().User.Value)) {
        throw 'The state directory is not owned by a trusted administrator. Inspect its permissions.'
    }
}

function Open-DeploymentLock {
    Assert-RealDirectory $install
    New-Item -Path $install -ItemType Directory -Force | Out-Null
    # The file lives in Program Files, where standard users cannot create or change it.
    [IO.File]::Open((Join-Path $install 'deployment.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
}

function Get-ManagedTask {
    param([string]$Name)
    $task = Get-ScheduledTask -TaskPath '\' -TaskName $Name -ErrorAction SilentlyContinue
    if (-not $task) { return }
    $executables = foreach ($root in @($install) + @($slots | ForEach-Object { Join-Path $install $_ })) {
        if ($Name -eq $appTask) { Join-Path $root '.venv\Scripts\python.exe' }
        else { Join-Path $root 'caddy.exe' }
    }
    if (@($task.Actions).Count -ne 1 -or $task.Actions[0].Execute -notin $executables) {
        throw "Task $Name exists and belongs to another installation."
    }
    $task
}

function Get-ManagedFirewall {
    $rule = Get-NetFirewallRule -Name $firewall -ErrorAction SilentlyContinue
    if (-not $rule) { return }
    $allowed = @(Join-Path $install 'caddy.exe') + @(
        $slots | ForEach-Object { Join-Path (Join-Path $install $_) 'caddy.exe' }
    )
    $program = ($rule | Get-NetFirewallApplicationFilter).Program
    if (@($rule).Count -ne 1 -or $program -notin $allowed) {
        throw "Firewall rule $firewall belongs to another installation."
    }
    $rule
}

function Set-DeploymentFirewall {
    param([string]$ProxyExecutable, [string]$Enabled = 'True')
    $rule = Get-ManagedFirewall
    if ($rule) { $rule | Remove-NetFirewallRule }
    if ($ProxyExecutable) {
        New-NetFirewallRule -Name $firewall -DisplayName 'MEP HTTPS ingress' -Direction Inbound `
            -Action Allow -Protocol TCP -LocalPort 80,443 -Program $ProxyExecutable -Profile Any `
            -Enabled $Enabled | Out-Null
    }
}

function Stop-Deployment {
    $proxy = Get-ManagedTask $proxyTask
    $app = Get-ManagedTask $appTask
    $rule = Get-ManagedFirewall
    if ($rule) { $rule | Disable-NetFirewallRule | Out-Null }
    if ($proxy) {
        $proxy | Disable-ScheduledTask | Out-Null
        $proxy | Stop-ScheduledTask
        Wait-LocalTaskExit $proxyTask 15
    }
    if ($app) {
        $app | Disable-ScheduledTask | Out-Null
        if ($app.Actions[0].Execute -eq (Join-Path $install '.venv\Scripts\python.exe')) {
            # Pilot installs did not implement a shutdown request. SQLite recovers on restart.
            $app | Stop-ScheduledTask
            Wait-LocalTaskExit $appTask 15
        } else {
            New-Item -ItemType File -Path $stopFile -Force | Out-Null
            # Up to two 600 s extraction calls, 240 s audio and shutdown margin.
            Wait-LocalTaskExit $appTask 1480
        }
    }
}

function Remove-DeploymentTasks {
    foreach ($name in @($appTask, $proxyTask)) {
        $task = Get-ManagedTask $name
        if ($task) { $task | Unregister-ScheduledTask -Confirm:$false }
    }
    if (Test-Path -LiteralPath $stopFile) { Remove-Item -LiteralPath $stopFile }
}

function Save-DeploymentJournal {
    $rule = Get-ManagedFirewall
    $previous = @{
        FirewallProgram = if ($rule) { ($rule | Get-NetFirewallApplicationFilter).Program } else { '' }
        FirewallEnabled = if ($rule) { [string]$rule.Enabled } else { 'False' }
        Tasks = @(foreach ($name in @($appTask, $proxyTask)) {
            $task = Get-ManagedTask $name
            if ($task) {
                @{
                    Name = $name
                    Xml = Export-ScheduledTask -TaskName $name -TaskPath '\'
                    Running = $task.State -eq 'Running'
                }
            }
        })
    }
    $previous | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath "$journal.tmp" -Encoding UTF8
    Move-Item -LiteralPath "$journal.tmp" -Destination $journal
}

function Restore-Deployment {
    if (-not (Test-Path -LiteralPath $journal)) { return }
    Write-Host 'Recovering the previous tasks and firewall rule.'
    $previous = Get-Content -LiteralPath $journal -Raw | ConvertFrom-Json
    Stop-Deployment
    Remove-DeploymentTasks
    foreach ($entry in $previous.Tasks) {
        Register-ScheduledTask -TaskName $entry.Name -TaskPath '\' -Xml $entry.Xml | Out-Null
        if ($entry.Running) { Start-ScheduledTask -TaskPath '\' -TaskName $entry.Name }
    }
    Set-DeploymentFirewall $previous.FirewallProgram $previous.FirewallEnabled
    Remove-Item -LiteralPath $journal
}

function Remove-ReleaseSlot {
    param([ValidateSet('release-a', 'release-b')][string]$Slot)
    $path = Join-Path $install $Slot
    Assert-RealDirectory $path
    if (Test-Path -LiteralPath $path) {
        $resolved = (Resolve-Path -LiteralPath $path).ProviderPath
        if ($resolved -ne $path) { throw "Unexpected release directory: $resolved" }
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}

function Remove-LegacyProgram {
    if (-not (Test-Path -LiteralPath (Join-Path $install 'deployment\windows\launch.py') -PathType Leaf)) { return }
    foreach ($item in @('app', 'scripts', 'deployment', '.venv', 'requirements.txt', 'constraints.txt', 'LICENSE', 'caddy.exe')) {
        $path = Join-Path $install $item
        if (Test-Path -LiteralPath $path) {
            $resolved = (Resolve-Path -LiteralPath $path).ProviderPath
            if ($resolved -ne $path -or ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw "Unexpected pilot program path: $path"
            }
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
}

function Wait-DeploymentReady {
    param([switch]$Proxy)
    $clock = [Diagnostics.Stopwatch]::StartNew()
    do {
        if ($Proxy) {
            $task = Get-ManagedTask $proxyTask
            $processIds = @(Get-CimInstance Win32_Process -Filter "Name='caddy.exe'" |
                Where-Object ExecutablePath -eq $task.Actions[0].Execute |
                ForEach-Object ProcessId)
            $listeners = @(Get-NetTCPConnection -LocalPort 443 -State Listen -ErrorAction SilentlyContinue)
            if ($task.State -eq 'Running' -and @($listeners | Where-Object {
                $_.OwningProcess -in $processIds
            }).Count) { return }
        } else {
            try {
                $request = [Net.HttpWebRequest][Net.WebRequest]::Create('http://127.0.0.1:8000/ready')
                $request.Proxy = $null
                $request.Timeout = 2000
                $response = $request.GetResponse()
                try {
                    if ($response.StatusCode -eq 200 -and (Get-ManagedTask $appTask).State -eq 'Running') {
                        return
                    }
                } finally { $response.Dispose() }
            } catch [Net.WebException] {
                if ($_.Exception.Response) { $_.Exception.Response.Dispose() }
            }
        }
        Start-Sleep -Milliseconds 750
    } while ($clock.Elapsed.TotalSeconds -lt 45)
    throw 'The new task did not become ready. See the operational logs under ProgramData.'
}
