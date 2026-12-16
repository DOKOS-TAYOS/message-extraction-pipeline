#Requires -Version 5.1
#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Installer,
    [Parameter(Mandatory)][string]$Update,
    [Parameter(Mandatory)][string]$Fixture,
    [Parameter(Mandatory)][string]$TestPython
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'lifecycle.ps1')
$receipt = Join-Path $env:ProgramFiles 'MessageExtractionPipeline Setup'
if ((Test-Path -LiteralPath $state) -or (Test-Path -LiteralPath $install) -or (Test-Path -LiteralPath $receipt)) {
    throw 'Run this smoke test only on a fresh isolated Windows installation.'
}

function Invoke-InstallerTest {
    param([string]$Executable, [string[]]$Arguments, [switch]$ExpectFailure)
    $process = Start-Process -FilePath $Executable -ArgumentList (
        @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART') + $Arguments
    ) -WindowStyle Hidden -Wait -PassThru
    if ($ExpectFailure) {
        if ($process.ExitCode -eq 0) { throw 'Setup unexpectedly succeeded.' }
        return
    }
    if ($process.ExitCode -ne 0) {
        $log = Join-Path $receipt 'diagnostics\setup.log'
        if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log | Write-Host }
        throw "Setup exited with code $($process.ExitCode)."
    }
}

Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', 'prepare', $Fixture)
Invoke-InstallerTest $Installer @('/LOG', ('/CONFIGDIR="{0}"' -f $Fixture))
Wait-DeploymentReady
$app = Get-ManagedTask $appTask
$principal = if ($app.Principal.UserId -like 'S-1-*') {
    $app.Principal.UserId
} else {
    ([Security.Principal.NTAccount]$app.Principal.UserId).Translate([Security.Principal.SecurityIdentifier]).Value
}
$trigger = $app.Triggers[0]
if ($principal -ne 'S-1-5-19' -or
    $app.Principal.LogonType -ne 'ServiceAccount' -or
    $trigger.CimClass.CimClassName -ne 'MSFT_TaskBootTrigger') {
    throw 'Startup task settings do not match the LocalService boot and recovery policy.'
}
if ((Get-ManagedTask $proxyTask) -or (Get-ManagedFirewall)) { throw 'Local installation opened public ingress.' }

$envFile = Join-Path $state '.env'
$standardSids = @('S-1-1-0', 'S-1-5-11', 'S-1-5-20', 'S-1-5-32-545')
foreach ($path in @($envFile, (Join-Path $state 'data\orders.sqlite3'))) {
    $sids = (Get-Acl -LiteralPath $path).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) |
        ForEach-Object { $_.IdentityReference.Value }
    if ($sids | Where-Object { $_ -in $standardSids }) { throw "Unexpected access on $path." }
}
Write-Host 'LocalService opened the protected database and responded to readiness.'

$release = $app.Actions[0].WorkingDirectory
$researchPattern = '^(?:audio_(?:candidate|gguf|large_whisper|specialized|vosk)_comparison|audio_research_inputs|compare_audio_models)\.py$'
if (Get-ChildItem -LiteralPath (Join-Path $release 'scripts') -File |
    Where-Object { $_.Name -cmatch $researchPattern }) {
    throw 'Historical model benchmark scripts must not be in the installed payload.'
}
foreach ($script in @('setup_audio.py', 'audio_smoke.py', 'audio_smoke_common.py',
    'maintenance.py', 'secure_backup.py', 'run.py', 'save_env.py', 'local_proxy.py')) {
    if (-not (Test-Path -LiteralPath (Join-Path $release "scripts\$script") -PathType Leaf)) {
        throw "Required operational script missing: $script"
    }
}
# Verify the selected offline pilot modules with the installed interpreter and
# installed launcher, in separate synthetic roots. Never repurpose the orders state.
$pilotPython = Join-Path $release '.venv\Scripts\python.exe'
$pilotLauncher = Join-Path $release 'deployment\windows\launch.py'
foreach ($pilot in @(
    @{ Name = 'time'; Action = 'prepare-time-pilot'; Database = 'time_tracking.sqlite3' },
    @{ Name = 'report'; Action = 'prepare-report-pilot'; Database = 'work_reports.sqlite3' }
)) {
    $pilotState = Join-Path $Fixture ('pilot-' + $pilot.Name)
    Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', $pilot.Action, $pilotState)
    Invoke-Checked $pilotPython @('-I', $pilotLauncher, 'pilot-preflight', '--state-dir', $pilotState)
    if (@(Get-ChildItem -LiteralPath (Join-Path $pilotState 'data') -Filter '*.sqlite3' -File).Count) {
        throw 'Pilot preflight opened a database.'
    }
    Invoke-Checked $pilotPython @('-I', $pilotLauncher, 'pilot-check', '--state-dir', $pilotState)
    $databases = @(Get-ChildItem -LiteralPath (Join-Path $pilotState 'data') -Filter '*.sqlite3' -File)
    if ($databases.Count -ne 1 -or $databases[0].Name -ne $pilot.Database) {
        throw 'Pilot opened the wrong database.'
    }
}
Wait-DeploymentReady
Write-Host 'Installed launcher checked both isolated supervised modules without changing the orders service.'
Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', 'seed-pilots', $Fixture)

# Provision only synthetic CI audio, outside both replaceable release slots.
# The independent base interpreter must also survive the application update.
$audioQualification = Join-Path $state 'audio-qualification'
New-Item -ItemType Directory -Path $audioQualification | Out-Null
Set-InstallAcl $audioQualification 'RX'
Copy-Item -LiteralPath (Join-Path $release 'python') -Destination $audioQualification -Recurse
$audioBase = Join-Path $audioQualification 'python\tools\python.exe'
$audioDiagnostics = Join-Path $audioQualification 'diagnostics'
New-Item -ItemType Directory -Path $audioDiagnostics | Out-Null
Set-InstallAcl $audioDiagnostics 'M'
Assert-OfficialPython $audioBase
$sourceRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).ProviderPath
Copy-Item -LiteralPath (Join-Path $sourceRoot 'tests\windows_audio_probe.py') -Destination $audioQualification
Copy-Item -LiteralPath (Join-Path $sourceRoot 'tests\fixtures\synthetic-voice.ogg') -Destination $audioQualification
$audioRuntime = Join-Path $audioQualification 'runtime'
Invoke-Checked $audioBase @('-I', (Join-Path $release 'scripts\setup_audio.py'),
    '--model', 'cohere-nano', '--model', 'parakeet-v3',
    '--max-model-bytes', '2500000000', '--directory', $audioRuntime)
# Python 3.13+ implements mkdir(mode=0o700) on Windows with a private DACL.
# Only after provisioning, grant the application identity read/execute.
# Reset descendants solely in this fresh trusted CI runtime, never in user data.
Assert-RealDirectory $audioRuntime
if (Get-ChildItem -LiteralPath $audioRuntime -Force -Recurse | Where-Object {
    $_.Attributes -band [IO.FileAttributes]::ReparsePoint
}) { throw 'Unexpected reparse point in the synthetic audio runtime.' }
Write-Host 'Optional runtime ACL before service authorization:'
Invoke-Checked 'icacls.exe' @($audioRuntime)
Set-InstallAcl $audioRuntime 'RX'
Invoke-Checked 'icacls.exe' @((Join-Path $audioRuntime '*'), '/reset', '/T', '/Q')
Write-Host 'Optional runtime ACL after service authorization:'
foreach ($path in @($audioRuntime, (Join-Path $audioRuntime 'venv\Scripts\python.exe'),
    (Join-Path $audioRuntime 'models\cohere-nano\cohere-transcribe-2-nano-q8_0.gguf'))) {
    Invoke-Checked 'icacls.exe' @($path)
    $sids = (Get-Acl -LiteralPath $path).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) |
        ForEach-Object { $_.IdentityReference.Value }
    if ($sids | Where-Object { $_ -in $standardSids }) {
        throw 'Unexpected broad or proxy access to the optional audio runtime.'
    }
}

function Test-InstalledAudioAsService {
    param([string]$Release)
    $name = 'MEP-TestAudio-' + [guid]::NewGuid().ToString('N')
    $workerPython = Join-Path $Release '.venv\Scripts\python.exe'
    $probe = Join-Path $audioQualification 'windows_audio_probe.py'
    $diagnostics = Join-Path $audioDiagnostics ($name + '.log')
    Register-LocalApplicationTask $name $workerPython `
        ('-I "{0}" --release "{1}" --qualification "{2}" --diagnostics "{3}"' -f $probe, $Release, $audioQualification, $diagnostics) `
        $Release 'S-1-5-19' -RestartCount 0
    try {
        $before = (Get-ScheduledTaskInfo -TaskPath '\' -TaskName $name).LastRunTime
        Start-ScheduledTask -TaskPath '\' -TaskName $name
        $deadline = (Get-Date).AddSeconds(360)
        do {
            Start-Sleep -Milliseconds 500
            $status = (Get-ScheduledTask -TaskPath '\' -TaskName $name).State
            $info = Get-ScheduledTaskInfo -TaskPath '\' -TaskName $name
            # Task state and result are separate queries. 0x41301 means
            # running, not a process exit code; allow the result to settle.
            if ($info.LastRunTime -gt $before -and $status -eq 'Ready' -and
                $info.LastTaskResult -ne 0x41301) {
                if ($info.LastTaskResult -ne 0) {
                    throw "LocalService audio probe failed: $($info.LastTaskResult)."
                }
                Write-Host 'LocalService passed read-only Cohere/Parakeet synthetic contrast.'
                return
            }
        } while ((Get-Date) -lt $deadline)
        throw 'LocalService audio probe timed out.'
    } finally {
        Stop-ScheduledTask -TaskPath '\' -TaskName $name -ErrorAction SilentlyContinue
        Wait-LocalTaskExit $name 15
        if (Test-Path -LiteralPath $diagnostics) {
            Get-Content -LiteralPath $diagnostics -Tail 100 | Write-Host
        } else {
            Write-Host 'No synthetic diagnostic log: check task launch and read/execute permissions.'
        }
        Unregister-ScheduledTask -TaskPath '\' -TaskName $name -Confirm:$false
    }
}
Test-InstalledAudioAsService $release

$proxyStorage = Join-Path $state 'proxy'
New-Item -ItemType Directory -Path $proxyStorage | Out-Null
Set-InstallAcl $proxyStorage '' 'M'
$check = Join-Path $release 'check-proxy-acl.ps1'
@'
$ErrorActionPreference = 'Stop'
$state = Join-Path $env:ProgramData 'MessageExtractionPipeline'
try {
    Get-Content -LiteralPath (Join-Path $state '.env') | Out-Null
    exit 2
} catch [UnauthorizedAccessException] {}
Set-Content -LiteralPath (Join-Path $state 'proxy\probe.txt') -Value 'ok'
'@ | Set-Content -LiteralPath $check -Encoding UTF8
$probeTask = 'MEP-TestProxyPermissions'
$powershell = Join-Path $PSHOME 'powershell.exe'
Register-LocalApplicationTask $probeTask $powershell `
    ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{0}"' -f $check) $release 'S-1-5-20'
try {
    Start-ScheduledTask -TaskPath '\' -TaskName $probeTask
    $probeFile = Join-Path $proxyStorage 'probe.txt'
    $deadline = (Get-Date).AddSeconds(15)
    while (-not (Test-Path -LiteralPath $probeFile) -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
    }
    if (-not (Test-Path -LiteralPath $probeFile)) { throw 'NetworkService ACL probe failed.' }
} finally {
    Unregister-ScheduledTask -TaskPath '\' -TaskName $probeTask -Confirm:$false
    Remove-Item -LiteralPath $check
}
$testProgram = Join-Path $release 'caddy.exe'
Set-DeploymentFirewall $testProgram 'False'
try {
    $rule = Get-ManagedFirewall
    $ports = $rule | Get-NetFirewallPortFilter
    if ($rule.Direction -ne 'Inbound' -or $rule.Enabled -ne 'False' -or $ports.Protocol -ne 'TCP' -or
        (@($ports.LocalPort | Sort-Object) -join ',') -ne '443,80') {
        throw 'Unexpected Windows Firewall rule scope.'
    }
} finally { Set-DeploymentFirewall }
Write-Host 'NetworkService can write proxy storage but cannot read .env. The disabled test rule is scoped to Caddy and TCP 80/443.'

$sourceFiles = @('.env', 'pipeline.toml', 'data\catalog.xlsx', 'data\template.xlsx', 'config\mapping.json')
$hashes = @{}
foreach ($file in $sourceFiles) {
    $hashes[$file] = (Get-FileHash -LiteralPath (Join-Path $state $file)).Hash
}
Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', 'insert', $state)

# End only the process that owns the test installation's local socket.
$listener = @(Get-NetTCPConnection -LocalPort 8000 -State Listen)
if ($listener.Count -ne 1 -or $listener[0].LocalAddress -ne '127.0.0.1') { throw 'Expected a single loopback listener.' }
$oldPid = $listener[0].OwningProcess
Stop-Process -Id $oldPid -Force
$deadline = (Get-Date).AddSeconds(30)
do {
    Start-Sleep -Seconds 2
    $new = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)
} until (($new.Count -eq 1 -and $new[0].OwningProcess -ne $oldPid) -or (Get-Date) -gt $deadline)
if ($new.Count -ne 1 -or $new[0].OwningProcess -eq $oldPid) { throw 'The launcher did not restart the failed process.' }
Wait-DeploymentReady
Write-Host 'The scheduled launcher recovered after an unexpected application process exit.'

# A bad mapping must not stop or replace the healthy running release.
$mappingFile = Join-Path $state 'config\mapping.json'
$originalMapping = [IO.File]::ReadAllBytes($mappingFile)
$activePid = (Get-NetTCPConnection -LocalPort 8000 -State Listen).OwningProcess
try {
    [IO.File]::WriteAllText($mappingFile, '{}')
    Invoke-InstallerTest $Update @('/LOG') -ExpectFailure
    Wait-DeploymentReady
    if ((Get-NetTCPConnection -LocalPort 8000 -State Listen).OwningProcess -ne $activePid -or
        (Get-ManagedTask $appTask).Actions[0].Execute -ne $app.Actions[0].Execute -or
        (Test-Path -LiteralPath $journal)) {
        throw 'Invalid staged configuration interrupted the healthy release.'
    }
} finally {
    [IO.File]::WriteAllBytes($mappingFile, $originalMapping)
}
Write-Host 'Invalid staged mapping was rejected without stopping the active release.'

# Put the machine into the same state as an interruption between stopping the
# old release and activating the candidate. The next EXE must recover it.
Save-DeploymentJournal
Stop-Deployment
Remove-DeploymentTasks
Invoke-InstallerTest $Update @('/LOG')
Wait-DeploymentReady
$newTask = Get-ManagedTask $appTask
if ($newTask.Actions[0].Execute -eq $app.Actions[0].Execute -or (Test-Path -LiteralPath $journal)) {
    throw 'The interrupted update was not recovered and committed.'
}
Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', 'verify', $state)
$operations = Join-Path $state 'data\logs\operations.log'
if (-not (Select-String -LiteralPath $operations -Pattern 'Application shutdown complete' -Quiet)) {
    throw 'The application did not complete graceful shutdown.'
}
Write-Host 'Installer recovered the interrupted update and preserved the synthetic order.'
$updatedRelease = $newTask.Actions[0].WorkingDirectory
foreach ($name in @('time', 'report')) {
    $pilotState = Join-Path $Fixture ('pilot-' + $name)
    Invoke-Checked (Join-Path $updatedRelease '.venv\Scripts\python.exe') @(
        '-I', (Join-Path $updatedRelease 'deployment\windows\launch.py'),
        'pilot-check', '--state-dir', $pilotState
    )
}
Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', 'verify-pilots', $Fixture)
Test-InstalledAudioAsService $newTask.Actions[0].WorkingDirectory
Write-Host 'The separate optional runtime survived the installed application update.'

$uninstaller = @(Get-ChildItem -LiteralPath $receipt -Filter 'unins*.exe')
if ($uninstaller.Count -ne 1) { throw 'Expected one registered installer uninstaller.' }
Invoke-InstallerTest $uninstaller[0].FullName @()
if ((Get-ManagedTask $appTask) -or (Get-ManagedTask $proxyTask) -or (Get-ManagedFirewall) -or
    @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue).Count) {
    throw 'An installed task, firewall rule or listener remains after uninstall.'
}
foreach ($slot in $slots) {
    if (Test-Path -LiteralPath (Join-Path $install $slot)) { throw 'A release remains after uninstall.' }
}
foreach ($file in $sourceFiles) {
    if ((Get-FileHash -LiteralPath (Join-Path $state $file)).Hash -ne $hashes[$file]) {
        throw "Configuration or catalog changed: $file"
    }
}
Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', 'verify', $state)
if (-not (Test-Path -LiteralPath (Join-Path $audioQualification 'runtime\catalog.json'))) {
    throw 'Uninstall removed the separate optional audio runtime.'
}
Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', 'verify-pilots', $Fixture)
Write-Host 'Uninstall removed the application runtime and preserved configuration, catalog, optional audio runtime, and the synthetic order.'


# The preceding deployment was fully synthetic and has been uninstalled.
# Preserve its state rather than repurposing it. Exercise each explicitly
# selected module in the same native install/update/uninstall lifecycle.
Move-Item -LiteralPath $state -Destination (Join-Path $Fixture 'preserved-orders-state')
foreach ($pilot in @(
    @{ Name = 'time'; Module = 'time_tracking'; Database = 'time_tracking.sqlite3' },
    @{ Name = 'report'; Module = 'work_reports'; Database = 'work_reports.sqlite3' }
)) {
    $pilotState = Join-Path $Fixture ('pilot-' + $pilot.Name)
    Invoke-InstallerTest $Installer @('/LOG', ('/CONFIGDIR="{0}"' -f $pilotState))
    Wait-DeploymentReady
    $pilotApp = Get-ManagedTask $appTask
    $response = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/ready' -TimeoutSec 5
    if ($response.module -ne $pilot.Module -or (Get-ManagedTask $proxyTask) -or (Get-ManagedFirewall)) {
        throw 'Wrong selected module or unexpected public ingress.'
    }
    $files = @(Get-ChildItem -LiteralPath (Join-Path $state 'data') -Filter '*.sqlite3' -File)
    if ($files.Count -ne 1 -or $files[0].Name -ne $pilot.Database) {
        throw 'Native module initialized an inactive database.'
    }
    Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', ('seed-installed-' + $pilot.Name), $state)
    $pilotFiles = @('.env', 'pipeline.toml', 'installation-module', 'data\catalog\current')
    $pilotHashes = @{}
    foreach ($file in $pilotFiles) {
        $pilotHashes[$file] = (Get-FileHash -LiteralPath (Join-Path $state $file)).Hash
    }

    # Exercise the same interrupted-update boundary as orders, without an
    # additional installer run. No messages are submitted to a model.
    Save-DeploymentJournal
    Stop-Deployment
    Remove-DeploymentTasks
    if (-not (Test-Path -LiteralPath $journal -PathType Leaf) -or
        (Get-ManagedTask $appTask) -or (Get-ManagedTask $proxyTask) -or
        @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue).Count) {
        throw 'Could not reproduce the interrupted pilot update boundary.'
    }
    Invoke-InstallerTest $Update @('/LOG')
    Wait-DeploymentReady
    if ((Get-ManagedTask $appTask).Actions[0].Execute -eq $pilotApp.Actions[0].Execute -or
        (Test-Path -LiteralPath $journal)) {
        throw 'Interrupted pilot update was not recovered and committed.'
    }
    $response = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/ready' -TimeoutSec 5
    if ($response.module -ne $pilot.Module -or (Get-ManagedTask $proxyTask) -or (Get-ManagedFirewall)) {
        throw 'Wrong recovered module or unexpected public ingress.'
    }
    $files = @(Get-ChildItem -LiteralPath (Join-Path $state 'data') -Filter '*.sqlite3' -File)
    if ($files.Count -ne 1 -or $files[0].Name -ne $pilot.Database) {
        throw 'Recovered module did not preserve its exclusive database.'
    }
    foreach ($file in $pilotFiles) {
        if ((Get-FileHash -LiteralPath (Join-Path $state $file)).Hash -ne $pilotHashes[$file]) {
            throw "Pilot configuration or catalog pointer changed during recovery: $file"
        }
    }
    Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', ('verify-installed-' + $pilot.Name), $state)
    Write-Host "Native selected module recovered interrupted update: $($pilot.Module)"
    $uninstaller = @(Get-ChildItem -LiteralPath $receipt -Filter 'unins*.exe')
    if ($uninstaller.Count -ne 1) { throw 'Expected one module uninstaller.' }
    Invoke-InstallerTest $uninstaller[0].FullName @()
    if ((Get-ManagedTask $appTask) -or (Get-ManagedTask $proxyTask) -or (Get-ManagedFirewall) -or
        @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue).Count) {
        throw 'Selected module remained active after uninstall.'
    }
    foreach ($slot in $slots) {
        if (Test-Path -LiteralPath (Join-Path $install $slot)) { throw 'A pilot release remains after uninstall.' }
    }
    if (Test-Path -LiteralPath $journal) { throw 'A pilot update journal remains after uninstall.' }
    $files = @(Get-ChildItem -LiteralPath (Join-Path $state 'data') -Filter '*.sqlite3' -File)
    if ($files.Count -ne 1 -or $files[0].Name -ne $pilot.Database) {
        throw 'Uninstall did not preserve the exclusive pilot database.'
    }
    foreach ($file in $pilotFiles) {
        if ((Get-FileHash -LiteralPath (Join-Path $state $file)).Hash -ne $pilotHashes[$file]) {
            throw "Pilot configuration or catalog pointer changed during uninstall: $file"
        }
    }
    Invoke-Checked $TestPython @('-m', 'tests.windows_install_fixture', ('verify-installed-' + $pilot.Name), $state)
    Move-Item -LiteralPath $state -Destination (Join-Path $Fixture ('preserved-' + $pilot.Name + '-state'))
    Write-Host "Native selected module install, recovery, update and uninstall passed: $($pilot.Module)"
}
