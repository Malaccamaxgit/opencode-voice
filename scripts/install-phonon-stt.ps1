# Install the default Phonon-2.5 CPU STT assets (Phonon-2.5 model, tinylid files and native tinyasr DLL).
# On Windows the installer copies the bundled pinned tinyasr DLL; no Rust toolchain is needed.
# -BuildTinyasr explicitly recompiles the pinned tinyasr source with Rust and the MSVC build tools.
param(
    [switch]$BuildTinyasr
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"
$revision = "c2e03f26442ab2e4b9e14c3919a85eede2f86d84"
$sourceUrl = "https://github.com/dkaraush/tinyasr/archive/$revision.zip"

if (-not (Test-Path -LiteralPath $python)) {
    throw "virtual environment python not found: $python. Run scripts\install.ps1 first."
}
Push-Location $repo
try {
    $modelsDir = (& $python -c "from daemon.config import models_dir; print(models_dir())").Trim()
    $target = Join-Path $modelsDir "phonon-stt"
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    $dllName = if ($IsWindows -or $env:OS -eq "Windows_NT") { "tinyasr.dll" } else { "libtinyasr.so" }
    $dllPath = Join-Path $target $dllName
    if ($BuildTinyasr) {
        $cargo = Get-Command cargo -ErrorAction SilentlyContinue
        if (-not $cargo) { throw "cargo was not found. Install Rust or copy a prebuilt $dllName into $target." }
        $buildRoot = Join-Path $env:LOCALAPPDATA "opencode\voice\tinyasr-build"
        $archive = Join-Path $env:TEMP "opencode\tinyasr-$revision.zip"
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $archive) | Out-Null
        if (-not (Test-Path -LiteralPath $archive)) {
            Write-Host "[phonon-stt] GET $sourceUrl"
            Invoke-WebRequest -Uri $sourceUrl -OutFile $archive
        }
        if (Test-Path -LiteralPath $buildRoot) { Remove-Item -LiteralPath $buildRoot -Recurse -Force }
        Expand-Archive -LiteralPath $archive -DestinationPath $buildRoot
        $sourceDir = Get-ChildItem -LiteralPath $buildRoot -Directory | Select-Object -First 1
        if (-not $sourceDir) { throw "tinyasr source archive did not unpack" }
        $cargoToml = Join-Path $sourceDir.FullName "Cargo.toml"
        $text = Get-Content -LiteralPath $cargoToml -Raw
        $wanted = 'crate-type = ["rlib", "staticlib", "cdylib"]'
        if ($text -notmatch [regex]::Escape($wanted)) {
            $text = $text -replace 'crate-type = \["rlib", "staticlib"\]', $wanted
            Set-Content -LiteralPath $cargoToml -Value $text -NoNewline -Encoding utf8
        }
        & cargo build --release --features c-api --manifest-path $cargoToml
        if ($LASTEXITCODE -ne 0) { throw "cargo build failed with exit code $LASTEXITCODE" }
        $built = Join-Path $sourceDir.FullName "target\release\$dllName"
        if (-not (Test-Path -LiteralPath $built)) { throw "built library not found: $built" }
        Copy-Item -LiteralPath $built -Destination $dllPath -Force
        $hash = (Get-FileHash -LiteralPath $dllPath -Algorithm SHA256).Hash
        Write-Host "[phonon-stt] built tinyasr revision $revision, SHA256=$hash"
    }
    $downloadArgs = @("--phonon-stt")
    if ($BuildTinyasr) { $downloadArgs += "--keep-rebuilt-tinyasr" }
    & $python scripts\download_assets.py @downloadArgs
    if ($LASTEXITCODE -ne 0) { throw "Phonon STT asset installation failed" }
} finally {
    Pop-Location
}
