[CmdletBinding()]
param([string]$IsccPath)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$candidates = @($IsccPath, $env:HOSTVECTOR_ISCC_PATH, $env:UFNS_ISCC_PATH)
foreach ($base in @($env:LOCALAPPDATA, $env:ProgramFiles, ${env:ProgramFiles(x86)})) {
    if ($base) {
        $candidates += Join-Path $base 'Inno Setup 6\ISCC.exe'
        $candidates += Join-Path $base 'Programs\Inno Setup 6\ISCC.exe'
    }
}
$command = Get-Command ISCC.exe -CommandType Application -ErrorAction SilentlyContinue
if ($command) { $candidates += $command.Source }
$iscc = $candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -First 1
if (-not $iscc) {
    throw 'ISCC.exe not found. Install Inno Setup 6.3+ from https://jrsoftware.org/isdl.php or specify -IsccPath.'
}
$iscc = (Resolve-Path -LiteralPath $iscc).Path
Write-Host "Inno Setup: $iscc"
& (Join-Path $root 'scripts\Publish-Desktop.cmd')
if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed.' }
if (-not (Test-Path -LiteralPath (Join-Path $root 'dist\win-x64\HostVector.Desktop.exe') -PathType Leaf)) { throw 'Published executable missing.' }
$out = Join-Path $root 'dist\installer'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('HostVector_Inno_' + [Guid]::NewGuid().ToString('N'))
$oldTemp = $env:TEMP; $oldTmp = $env:TMP
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
    $env:TEMP = $tmp; $env:TMP = $tmp
    $built = Join-Path $tmp 'HostVector-Setup-x64.exe'
    $ok = $false
    for ($i=1; $i -le 3; $i++) {
        if (Test-Path -LiteralPath $built) { Remove-Item -LiteralPath $built -Force }
        Write-Host "Installer build attempt $i/3"
        & $iscc "/O$tmp" (Join-Path $root 'installer\HostVector.iss')
        if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $built -PathType Leaf) -and (Get-Item -LiteralPath $built).Length -gt 0) { $ok = $true; break }
        if ($i -lt 3) { Start-Sleep -Seconds 2 }
    }
    if (-not $ok) { throw 'Installer compilation failed. Inspect ISCC and antivirus logs; do not disable protection.' }
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    $dest = Join-Path $out 'HostVector-Setup-x64.exe'
    Copy-Item -LiteralPath $built -Destination $dest -Force
    if ((Get-FileHash -LiteralPath $built).Hash -ne (Get-FileHash -LiteralPath $dest).Hash) { throw 'Installer copy verification failed.' }
    $release = & (Join-Path $PSScriptRoot 'Get-ReleaseFolder.ps1')
    Copy-Item -LiteralPath $dest -Destination (Join-Path $release 'HostVector-Setup-x64.exe') -Force
    Write-Host "Release installer: $release\HostVector-Setup-x64.exe"
    Write-Host "Installer: $dest"
    Get-FileHash -LiteralPath $dest -Algorithm SHA256
} finally {
    $env:TEMP = $oldTemp; $env:TMP = $oldTmp
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
