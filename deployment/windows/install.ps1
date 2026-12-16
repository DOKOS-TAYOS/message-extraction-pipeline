#Requires -Version 5.1
#Requires -RunAsAdministrator
[CmdletBinding(DefaultParameterSetName = 'Provided')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Provided')][string]$PythonExe,
    [Parameter(Mandatory, ParameterSetName = 'Bundled')][string]$PythonPackage,
    [string]$ConfigDirectory,
    [string]$CaddyExe,
    [string]$BundledCaddy,
    [string[]]$PublicJson,
    [switch]$DisableCaddy
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'lifecycle.ps1')

$source = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).ProviderPath
if ($PythonExe) {
    $python = (Resolve-Path -LiteralPath $PythonExe).ProviderPath
    if (-not $python.StartsWith($env:ProgramFiles + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Select an all-users, administrator-owned Python executable under Program Files.'
    }
}
if ($DisableCaddy -and ($CaddyExe -or $PSBoundParameters.ContainsKey('PublicJson'))) {
    throw 'DisableCaddy cannot be combined with CaddyExe or PublicJson.'
}
$lock = Open-DeploymentLock
try {
    Set-InstallAcl $install 'RX' 'RX'
    $legacy = Test-Path -LiteralPath (Join-Path $install 'deployment\windows\launch.py') -PathType Leaf
    if (Test-Path -LiteralPath $state) { Initialize-PrivateState }
    if ((Test-Path -LiteralPath $state) -and -not (Test-Path -LiteralPath $marker) -and -not $legacy) {
        if (@(Get-ChildItem -LiteralPath $state -Force).Count) {
            throw 'An unrecognized state directory exists. Inspect it before installing.'
        }
    }
    Restore-Deployment
    $oldApp = Get-ManagedTask $appTask
    $oldProxy = Get-ManagedTask $proxyTask
    $null = Get-ManagedFirewall
    $data = Join-Path $state 'data'
    $mapping = Join-Path $state 'config'
    $seedFiles = @('.env', 'pipeline.toml', 'instructions.txt', 'data\catalog.xlsx', 'data\template.xlsx', 'config\mapping.json')
    if (-not (Test-Path -LiteralPath $marker)) {
        if (-not $legacy) {
            if (-not $ConfigDirectory) { throw 'Select the private setup folder.' }
            if (-not (Test-Path -LiteralPath (Join-Path $ConfigDirectory '.env') -PathType Leaf) -or
                (-not (Test-Path -LiteralPath (Join-Path $ConfigDirectory 'data\catalog.xlsx') -PathType Leaf) -and
                 -not (Test-Path -LiteralPath (Join-Path $ConfigDirectory 'data\catalog\current') -PathType Leaf))) {
                throw 'Missing private environment or selected module catalog.'
            }
        }
        Initialize-PrivateState
        Set-InstallAcl $state 'RX'
        New-Item -ItemType File -Path $marker | Out-Null
    }
    foreach ($directory in @($data, $mapping)) {
        Assert-RealDirectory $directory
        New-Item -ItemType Directory -Path $directory -Force | Out-Null
    }
    Set-InstallAcl $data 'M'
    if ($ConfigDirectory -and -not $oldApp) {
        foreach ($file in $seedFiles) {
            $from = Join-Path $ConfigDirectory $file
            $to = Join-Path $state $file
            if ((Test-Path -LiteralPath $from -PathType Leaf) -and -not (Test-Path -LiteralPath $to)) {
                Copy-Item -LiteralPath $from -Destination "$to.seed" -Force
                Move-Item -LiteralPath "$to.seed" -Destination $to
            }
        }
    }
    $defaultMapping = Join-Path $mapping 'mapping.json'
    if (-not (Test-Path -LiteralPath $defaultMapping)) {
        Copy-Item -LiteralPath (Join-Path $source 'config\mapping.json') -Destination "$defaultMapping.seed" -Force
        Move-Item -LiteralPath "$defaultMapping.seed" -Destination $defaultMapping
    }

    $public = -not $DisableCaddy -and ($CaddyExe -or $oldProxy)
    if (-not $public -and $PublicJson) { throw 'Public JSON ingress requires Caddy.' }
    if ($public -and $oldProxy) {
        $oldCaddy = $oldProxy.Actions[0].Execute
        if (-not $CaddyExe) {
            $CaddyExe = if ($BundledCaddy) { $BundledCaddy } else { $oldCaddy }
        }
        if (-not $PSBoundParameters.ContainsKey('PublicJson')) {
            $saved = Join-Path (Split-Path -Parent $oldCaddy) 'public-json.txt'
            if (Test-Path -LiteralPath $saved) {
                $PublicJson = @(Get-Content -LiteralPath $saved)
            } else {
                # Recover the explicit JSON list from the pilot's generated config.
                $legacyConfig = Join-Path $state 'Caddyfile.local'
                $PublicJson = @(Get-Content -LiteralPath $legacyConfig | ForEach-Object {
                    if ($_ -cmatch '^\s+path /ingest/([a-z0-9_-]+)\s*$') { $Matches[1] }
                })
            }
        }
    }

    # The running release keeps its absolute venv path throughout staging and rollback.
    $slot = 'release-a'
    $release = Join-Path $install $slot
    if ($oldApp -and $oldApp.Actions[0].Execute -eq (Join-Path $release '.venv\Scripts\python.exe')) {
        $slot = 'release-b'
        $release = Join-Path $install $slot
    }
    if ($oldProxy -and $oldProxy.Actions[0].Execute -eq (Join-Path $release 'caddy.exe')) {
        throw 'Active tasks refer to inconsistent releases. Inspect them before updating.'
    }
    Remove-ReleaseSlot $slot
    New-Item -ItemType Directory -Path $release | Out-Null
    if ($PythonPackage) {
        $pythonRoot = Join-Path $release 'python'
        Expand-Archive -LiteralPath $PythonPackage -DestinationPath $pythonRoot
        $python = Join-Path $pythonRoot 'tools\python.exe'
        Assert-OfficialPython $python
    }
    Invoke-Checked $python @('-I', '-c', 'import sys; assert sys.version_info[:2] in {(3,12),(3,13),(3,14)} and sys.maxsize > 2**32')
    foreach ($item in @('app', 'scripts', 'deployment', 'requirements.txt', 'constraints.txt', 'LICENSE')) {
        Copy-Item -LiteralPath (Join-Path $source $item) -Destination $release -Recurse
    }
    Invoke-Checked $python @('-I', '-m', 'venv', (Join-Path $release '.venv'))
    $venv = Join-Path $release '.venv\Scripts\python.exe'
    $previousPipConfig = $env:PIP_CONFIG_FILE
    try {
        $env:PIP_CONFIG_FILE = 'nul'
        Invoke-Checked $venv @(
            '-I', '-m', 'pip', '--isolated', 'install', '--disable-pip-version-check', '--no-input',
            '--index-url', 'https://pypi.org/simple', '--only-binary=:all:',
            '-r', (Join-Path $release 'requirements.txt'), '-c', (Join-Path $release 'constraints.txt')
        )
    } finally {
        $env:PIP_CONFIG_FILE = $previousPipConfig
    }
    Invoke-Checked $venv @('-I', '-m', 'pip', 'check')
    $launcher = Join-Path $release 'deployment\windows\launch.py'
    $module = Invoke-Checked $venv @('-I', $launcher, 'installation-module', '--state-dir', $state)
    if ($module -notin @('orders', 'time_tracking', 'work_reports')) { throw 'Unknown installed module.' }
    $moduleMarker = Join-Path $state 'installation-module'
    if ($oldApp -and -not (Test-Path -LiteralPath $moduleMarker) -and $module -ne 'orders') {
        throw 'An existing orders deployment cannot be converted in place.'
    }
    if ($module -ne 'orders') {
        if ($public -or $PublicJson) { throw 'Supervised modules are loopback-only.' }
        $catalog = Join-Path $data 'catalog'
        Assert-RealDirectory $catalog
        if (-not (Test-Path -LiteralPath $catalog)) {
            if (-not $ConfigDirectory -or $oldApp) { throw 'Missing published pilot catalog.' }
            $seed = Join-Path $ConfigDirectory 'data\catalog'
            Assert-RealDirectory $seed
            Invoke-Checked $venv @('-I', $launcher, 'seed-catalog', '--state-dir', $state, '--catalog-source', $seed)
            # Moved staging directories may retain a private DACL on Python 3.13.
            Set-InstallAcl $catalog 'RX'
            Invoke-Checked 'icacls.exe' @((Join-Path $catalog '*'), '/reset', '/T')
        }
    }

    if ($public) {
        $storage = Join-Path $state 'proxy'
        Assert-RealDirectory $storage
        New-Item -ItemType Directory -Path $storage -Force | Out-Null
        Set-InstallAcl $storage '' 'M'
        $caddy = Join-Path $release 'caddy.exe'
        Copy-Item -LiteralPath $CaddyExe -Destination $caddy
        $caddyfile = Join-Path $release 'Caddyfile.local'
        $proxyArgs = @('-I', $launcher, 'proxy', '--state-dir', $state,
            '--proxy-output', $caddyfile, '--proxy-storage', $storage)
        foreach ($name in $PublicJson) { $proxyArgs += @('--public-json', $name) }
        [IO.File]::WriteAllLines((Join-Path $release 'public-json.txt'), [string[]]@($PublicJson | Where-Object { $_ }))
        Invoke-Checked $venv $proxyArgs
        Invoke-Checked $caddy @('validate', '--config', $caddyfile, '--adapter', 'caddyfile')
    }

    # Validate the staged application while the current release is still serving.
    # Do not open or migrate its live database during staging.
    Invoke-Checked $venv @('-I', $launcher, 'preflight', '--state-dir', $state)
    if (-not (Test-Path -LiteralPath $moduleMarker)) {
        [IO.File]::WriteAllText($moduleMarker, $module, [Text.Encoding]::ASCII)
    }

    Save-DeploymentJournal
    try {
        Stop-Deployment
        Remove-DeploymentTasks
        if (@(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue).Count) {
            throw 'Port 8000 is already in use. Close the other local application before retrying.'
        }
        Set-DeploymentFirewall
        Register-LocalApplicationTask $appTask $venv `
            ('-I "{0}" app --state-dir "{1}"' -f $launcher, $state) $release -RestartCount 0
        Start-ScheduledTask -TaskPath '\' -TaskName $appTask
        Wait-DeploymentReady
        if ($public) {
            Register-LocalApplicationTask $proxyTask $caddy `
                ('run --config "{0}" --adapter caddyfile' -f $caddyfile) $release 'S-1-5-20'
            Set-DeploymentFirewall $caddy 'False'
            Start-ScheduledTask -TaskPath '\' -TaskName $proxyTask
            Wait-DeploymentReady -Proxy
            Enable-NetFirewallRule -Name $firewall | Out-Null
        }
        Remove-Item -LiteralPath $journal
    } catch {
        $failure = $_
        Restore-Deployment
        throw $failure
    }
    Write-Host 'The application is ready at http://127.0.0.1:8000.'
} finally {
    $lock.Dispose()
}
