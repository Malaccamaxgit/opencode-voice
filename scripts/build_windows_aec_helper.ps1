#requires -Version 7
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$source = Join-Path $root 'daemon\windows_aec_helper.cs'
$output = Join-Path $root 'daemon\bin\windows-aec-helper.exe'
$compiler = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $compiler)) {
    throw 'The Windows .NET Framework compiler is required to build the AEC helper.'
}
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $output) | Out-Null
& $compiler /nologo /target:exe /platform:x64 "/out:$output" "$source"
if ($LASTEXITCODE -ne 0) {
    throw "AEC helper build failed with exit code $LASTEXITCODE"
}
Write-Output "built=$output"
