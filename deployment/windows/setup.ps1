#Requires -Version 5.1
#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Payload,
    [Parameter(Mandatory)][string]$PythonInstaller,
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
    $pythonRoot = Join-Path $env:ProgramFiles 'Python314'
    $python = Join-Path $pythonRoot 'python.exe'
    $minimum = [version]'3.14.10'
    if ((-not (Test-Path -LiteralPath $python -PathType Leaf)) -or
        ([version](Get-Item -LiteralPath $python).VersionInfo.ProductVersion -lt $minimum)) {
        $signature = Get-AuthenticodeSignature -LiteralPath $PythonInstaller
        if ($signature.Status -ne 'Valid' -or
            $signature.SignerCertificate.Subject -notmatch 'CN=Python Software Foundation(?:,|$)') {
            throw 'The bundled Python installer does not have a valid Python Software Foundation signature.'
        }
        $arguments = @('/quiet', 'InstallAllUsers=1', 'PrependPath=0', 'Include_launcher=0',
            'Include_test=0', 'Include_doc=0', 'Include_tcltk=0', 'Shortcuts=0',
            ('TargetDir="{0}"' -f $pythonRoot))
        $process = Start-Process -FilePath $PythonInstaller -ArgumentList $arguments -Wait -WindowStyle Hidden -PassThru
        if ($process.ExitCode -notin @(0, 3010)) {
            throw "Python setup returned exit code $($process.ExitCode)."
        }
    }

    $caddy = Join-Path $root 'caddy.exe'
    $options = @{ PythonExe = $python; BundledCaddy = $caddy }
    if ($ConfigDirectory) { $options.ConfigDirectory = $ConfigDirectory }
    if ($EnableCaddy) { $options.CaddyExe = $caddy }
    & (Join-Path $root 'deployment\windows\install.ps1') @options
} catch {
    Write-Host ($_ | Out-String)
    throw
} finally {
    Stop-Transcript | Out-Null
}
