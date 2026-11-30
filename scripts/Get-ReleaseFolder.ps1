$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $root 'dist\release'
if ((Split-Path -Leaf $root) -eq 'GitHub-Source') { $out = Join-Path (Split-Path -Parent $root) 'Release-Assets' }
New-Item -ItemType Directory -Force -Path $out | Out-Null
$out
