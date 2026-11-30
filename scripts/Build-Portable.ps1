$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
& (Join-Path $PSScriptRoot 'Publish-Desktop.cmd')
if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed.' }
$publish = Join-Path $root 'dist\win-x64'
if (!(Test-Path -LiteralPath (Join-Path $publish 'HostVector.Desktop.exe') -PathType Leaf)) { throw 'Published executable missing.' }
$out = & (Join-Path $PSScriptRoot 'Get-ReleaseFolder.ps1')
$dest = Join-Path $out 'HostVector-Portable-x64.zip'
Compress-Archive -Path "$publish\*" -DestinationPath $dest -Force
if (!(Test-Path -LiteralPath $dest -PathType Leaf)) { throw 'Portable archive missing.' }
Write-Host "Portable archive: $dest"
