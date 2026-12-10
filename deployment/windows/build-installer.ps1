#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$ISCC,
    [ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version = '0.1.0'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
. (Join-Path $PSScriptRoot 'lifecycle.ps1')

function Save-VerifiedDownload {
    param([string]$Uri, [string]$Target, [string]$Sha256)
    Invoke-WebRequest -UseBasicParsing -Uri $Uri -OutFile $Target
    if ((Get-FileHash -LiteralPath $Target -Algorithm SHA256).Hash -ne $Sha256) {
        throw "SHA-256 mismatch for $Uri."
    }
}

$source = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).ProviderPath
$stage = Join-Path ([IO.Path]::GetTempPath()) ('mep-build-' + [guid]::NewGuid().ToString('N'))
$payload = Join-Path $stage 'payload'
New-Item -ItemType Directory -Path $payload | Out-Null
Push-Location -LiteralPath $source
try {
    # Use the Git index. Ignored config, caches, data and local binaries cannot enter the package.
    $files = @(git ls-files | Where-Object {
        $_ -cmatch '^app/(?:[^/]+\.py|templates/[^/]+\.html|static/[^/]+\.(?:css|js))$' -or
        ($_ -cmatch '^scripts/[^/]+\.py$' -and
            $_ -cnotmatch '^scripts/(?:audio_(?:candidate|gguf|large_whisper|specialized|vosk)_comparison|audio_research_inputs|compare_audio_models)\.py$') -or
        $_ -in @('deployment/__init__.py', 'deployment/caddy_config.py', 'deployment/windows/install.ps1',
            'deployment/windows/launch.py', 'deployment/windows/lifecycle.ps1', 'deployment/windows/status.ps1',
            'deployment/windows/tasks.ps1', 'deployment/windows/unregister.ps1', 'deployment/windows/setup.ps1',
            'requirements.txt', 'constraints.txt', 'LICENSE', 'config/mapping.json')
    })
    if ($LASTEXITCODE -ne 0) { throw 'Cannot list tracked source files.' }
    $prefix = ($payload -replace '\\', '/') + '/'
    Invoke-Checked 'git' (@('checkout-index', "--prefix=$prefix", '--') + $files)

    $pythonPackage = Join-Path $stage 'python-runtime.zip'
    Save-VerifiedDownload 'https://api.nuget.org/v3-flatcontainer/python/3.14.10/python.3.14.10.nupkg' `
        $pythonPackage 'f54ba67c9951c3d773ea47d2bb095150c037c399f0423a968bcda22809241784'
    Expand-Archive -LiteralPath $pythonPackage -DestinationPath (Join-Path $stage 'python')
    Assert-OfficialPython (Join-Path $stage 'python\tools\python.exe')

    $caddyZip = Join-Path $stage 'caddy.zip'
    Save-VerifiedDownload 'https://github.com/caddyserver/caddy/releases/download/v2.11.9/caddy_2.11.9_windows_amd64.zip' `
        $caddyZip 'ad93112d335ee687100c4c9f11bced16ca590377976b7fe7883882b9e797e472'
    $caddyFiles = Join-Path $stage 'caddy'
    Expand-Archive -LiteralPath $caddyZip -DestinationPath $caddyFiles
    Copy-Item -LiteralPath (Join-Path $caddyFiles 'caddy.exe') -Destination $payload

    if (-not $ISCC) {
        $compilerInstaller = Join-Path $stage 'inno-installer.exe'
        Save-VerifiedDownload 'https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe' `
            $compilerInstaller 'a549929319f9120716677c685535ca4671e4b937b5fdc87e2585f32d8eb30e8c'
        if ((Get-AuthenticodeSignature -LiteralPath $compilerInstaller).Status -ne 'Valid') {
            throw 'Invalid Authenticode signature on the official Inno Setup installer.'
        }
        $compilerDir = Join-Path $env:LOCALAPPDATA 'Programs\MEP Build Tools\Inno Setup 6'
        Start-Process -FilePath $compilerInstaller -ArgumentList @('/CURRENTUSER', '/VERYSILENT',
            '/SUPPRESSMSGBOXES', '/NORESTART', '/NOICONS', ('/DIR="{0}"' -f $compilerDir)) -Wait -WindowStyle Hidden
        $ISCC = Join-Path $compilerDir 'ISCC.exe'
    }
    if (-not (Test-Path -LiteralPath $ISCC -PathType Leaf)) { throw 'ISCC.exe was not found. Pass its path with -ISCC.' }
    Compress-Archive -Path (Join-Path $payload '*') -DestinationPath (Join-Path $stage 'payload.zip')
    $output = Join-Path $source 'dist'
    Invoke-Checked $ISCC @("/DStage=$stage", "/DAppVersion=$Version", "/O$output", (Join-Path $PSScriptRoot 'installer.iss'))
    Get-FileHash -LiteralPath (Join-Path $output "MessageExtractionPipeline-$Version-x64.exe")
} finally {
    Pop-Location
    $resolved = (Resolve-Path -LiteralPath $stage).ProviderPath
    if ($resolved -eq $stage) { Remove-Item -LiteralPath $resolved -Recurse -Force }
}
