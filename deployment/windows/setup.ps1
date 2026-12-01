#Requires -Version 5.1
#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Payload,
    [Parameter(Mandatory)][string]$PythonPackage,
    [string]$ConfigDirectory,
    [switch]$EnableCaddy
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Join-Path (Split-Path -Parent $Payload) 'payload'
Expand-Archive -LiteralPath $Payload -DestinationPath $root -Force
. (Join-Path $root 'deployment\windows\lifecycle.ps1')

$diagnostics = Join-Path $env:ProgramFiles 'MessageExtractionPipeline Setup\diagnostics'
Assert-RealDirectory (Split-Path -Parent $diagnostics)
Assert-RealDirectory $diagnostics
New-Item -ItemType Directory -Path $diagnostics -Force | Out-Null
Set-InstallAcl $diagnostics
Start-Transcript -LiteralPath (Join-Path $diagnostics 'setup.log') | Out-Null
try {
    $caddy = Join-Path $root 'caddy.exe'
    $options = @{ PythonPackage = $PythonPackage; BundledCaddy = $caddy }
    if ($ConfigDirectory) { $options.ConfigDirectory = $ConfigDirectory }
    if ($EnableCaddy) { $options.CaddyExe = $caddy }
    & (Join-Path $root 'deployment\windows\install.ps1') @options
} catch {
    Write-Host ($_ | Out-String)
    throw
} finally {
    Stop-Transcript | Out-Null
}
