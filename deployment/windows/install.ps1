#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
.SYNOPSIS
Install the native application on a dedicated Windows laptop.
.DESCRIPTION
Run Windows PowerShell as administrator from a clean, trusted checkout.
Python must be installed for all users. Supply an official Caddy executable
only when inbound HTTPS is needed. No credentials are passed in arguments.
This is the script-based installation path, not a compiled GUI installer.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PythonExe,
    [Parameter(Mandatory)][string]$ConfigDirectory,
    [string]$CaddyExe,
    [string[]]$PublicJson = @()
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tasks.ps1')

$source = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$config = (Resolve-Path $ConfigDirectory).Path
$python = (Resolve-Path $PythonExe).Path
$install = Join-Path $env:ProgramFiles 'MessageExtractionPipeline'
$state = Join-Path $env:ProgramData 'MessageExtractionPipeline'
$appTask = 'MEP-Application'
$proxyTask = 'MEP-Caddy'
$firewall = 'MEP-Caddy-Inbound'
$public = -not [string]::IsNullOrWhiteSpace($CaddyExe)

function Invoke-Checked {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed (exit $LASTEXITCODE): $Executable"
    }
}

function Set-InstallAcl {
    param([string]$Path, [string]$ServiceAccess = 'RX')
    # Well-known SIDs are independent of Windows display language.
    Invoke-Checked 'icacls.exe' @(
        $Path, '/inheritance:r', '/grant:r',
        '*S-1-5-18:(OI)(CI)F',
        '*S-1-5-32-544:(OI)(CI)F',
        ("*S-1-5-19:(OI)(CI)" + $ServiceAccess)
    )
}

foreach ($path in @($install, $state)) {
    if (Test-Path -LiteralPath $path) {
        throw "Existing installation or data directory: $path. Do not overwrite it."
    }
}
foreach ($name in @($appTask, $proxyTask)) {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        throw "Existing task: $name. Inspect it before installing."
    }
}
if (Get-NetFirewallRule -Name $firewall -ErrorAction SilentlyContinue) {
    throw "Existing firewall rule: $firewall. Inspect it before installing."
}
foreach ($file in @('.env', 'data\catalog.xlsx')) {
    if (-not (Test-Path -LiteralPath (Join-Path $config $file) -PathType Leaf)) {
        throw "Missing configuration file: $file"
    }
}
if (-not $public -and $PublicJson.Count) {
    throw 'Public JSON ingress requires Caddy.'
}
if ($public) {
    $CaddyExe = (Resolve-Path $CaddyExe).Path
    Invoke-Checked $CaddyExe @('version')
}
Invoke-Checked $python @('-c', 'import sys; assert sys.version_info[:2] in {(3, 12), (3, 13)}')

# Do not put credentials in the administrator-owned program directory.
New-Item -ItemType Directory -Path $install, $state | Out-Null
Set-InstallAcl $install
Set-InstallAcl $state
foreach ($item in @('app', 'scripts', 'deployment', 'requirements.txt', 'constraints.txt', 'LICENSE')) {
    Copy-Item -LiteralPath (Join-Path $source $item) -Destination $install -Recurse
}
$data = Join-Path $state 'data'
$mapping = Join-Path $state 'config'
New-Item -ItemType Directory -Path $data, $mapping | Out-Null
Set-InstallAcl $data 'M'
foreach ($file in @('.env', 'pipeline.toml', 'instructions.txt', 'data\catalog.xlsx', 'data\template.xlsx')) {
    $from = Join-Path $config $file
    if (Test-Path -LiteralPath $from -PathType Leaf) {
        Copy-Item -LiteralPath $from -Destination (Join-Path $state $file)
    }
}
$mappingSource = Join-Path $config 'config\mapping.json'
if (-not (Test-Path -LiteralPath $mappingSource -PathType Leaf)) {
    $mappingSource = Join-Path $source 'config\mapping.json'
}
Copy-Item -LiteralPath $mappingSource -Destination (Join-Path $mapping 'mapping.json')

Invoke-Checked $python @('-m', 'venv', (Join-Path $install '.venv'))
$venv = Join-Path $install '.venv\Scripts\python.exe'
Invoke-Checked $venv @(
    '-m', 'pip', 'install', '--only-binary=:all:',
    '-r', (Join-Path $install 'requirements.txt'),
    '-c', (Join-Path $install 'constraints.txt')
)
Invoke-Checked $venv @('-m', 'pip', 'check')

$launcher = Join-Path $install 'deployment\windows\launch.py'
Invoke-Checked $venv @('-I', $launcher, 'check', '--state-dir', $state)
if ($public) {
    $caddy = Join-Path $install 'caddy.exe'
    Copy-Item -LiteralPath $CaddyExe -Destination $caddy
    $proxyArgs = @('-I', $launcher, 'proxy', '--state-dir', $state)
    foreach ($name in $PublicJson) {
        $proxyArgs += @('--public-json', $name)
    }
    Invoke-Checked $venv $proxyArgs
    $caddyfile = Join-Path $state 'Caddyfile.local'
    Invoke-Checked $caddy @('validate', '--config', $caddyfile, '--adapter', 'caddyfile')
}

# Register tasks only after local validation. The app binds to loopback.
$registered = @()
$ruleCreated = $false
try {
    $appOptions = @{
        Name = $appTask
        Executable = $venv
        Arguments = ('-I "{0}" app --state-dir "{1}"' -f $launcher, $state)
        WorkingDirectory = $install
    }
    Register-LocalApplicationTask @appOptions
    $registered += $appTask
    if ($public) {
        $proxyOptions = @{
            Name = $proxyTask
            Executable = $caddy
            Arguments = ('run --config "{0}" --adapter caddyfile' -f $caddyfile)
            WorkingDirectory = $state
        }
        Register-LocalApplicationTask @proxyOptions
        $registered += $proxyTask
        $ruleOptions = @{
            Name = $firewall
            DisplayName = 'MEP HTTPS ingress'
            Direction = 'Inbound'
            Action = 'Allow'
            Protocol = 'TCP'
            LocalPort = @(80, 443)
            Program = $caddy
            Profile = 'Any'
        }
        New-NetFirewallRule @ruleOptions | Out-Null
        $ruleCreated = $true
    }
    foreach ($name in $registered) {
        Start-ScheduledTask -TaskName $name
    }
} catch {
    foreach ($name in $registered) {
        Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    }
    if ($ruleCreated) {
        Remove-NetFirewallRule -Name $firewall -ErrorAction SilentlyContinue
    }
    throw
}
Write-Host 'Tasks registered. Open http://127.0.0.1:8000 after checking readiness.'
Write-Host 'Configuration and orders remain in ProgramData. Router/DNS setup is separate.'
