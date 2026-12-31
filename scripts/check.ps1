# Run the project checks. Unit tests need no models or audio devices.
# Use -Integration to include real local model inference.
param(
    [switch]$Integration
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    throw "virtual environment python not found: $python. Run scripts\install.ps1 first"
}

Push-Location $repo
try {
    $env:PYTHONIOENCODING = "utf-8"
    $marker = if ($Integration) { "not manual" } else { "not integration and not manual" }
    Write-Host "[check] pytest -m `"$marker`""
    & $python -m pytest -q -m $marker --cov=daemon --cov-branch --cov-report=term-missing
    if ($LASTEXITCODE -ne 0) { throw "pytest failed with exit code $LASTEXITCODE" }

    Write-Host "[check] ruff check ."
    & $python -m ruff check .
    if ($LASTEXITCODE -ne 0) { throw "Ruff check failed with exit code $LASTEXITCODE" }

    Write-Host "[check] ruff format --check ."
    & $python -m ruff format --check .
    if ($LASTEXITCODE -ne 0) { throw "Ruff format check failed with exit code $LASTEXITCODE" }

    # The .ts files carry type annotations, which "node --check" cannot parse.
    # Both tsc runs below parse and check every TypeScript file of both hosts.
    $tsc = Join-Path $repo "node_modules\.bin\tsc.cmd"
    if (-not (Test-Path -LiteralPath $tsc)) {
        throw "TypeScript compiler missing. Run npm install --no-audit --no-fund first."
    }
    Write-Host "[check] tsc -p tsconfig.json"
    & $tsc -p tsconfig.json
    if ($LASTEXITCODE -ne 0) { throw "TypeScript check failed with exit code $LASTEXITCODE" }

    Write-Host "[check] tsc -p gui/tsconfig.json"
    & $tsc -p gui/tsconfig.json
    if ($LASTEXITCODE -ne 0) { throw "Desktop TypeScript check failed with exit code $LASTEXITCODE" }

    if (Test-Path -LiteralPath "tests\js") {
        Write-Host "[check] node --test tests/js/*.test.mjs"
        & node --test --test-timeout=30000 "tests/js/*.test.mjs"
        if ($LASTEXITCODE -ne 0) { throw "JavaScript tests failed with exit code $LASTEXITCODE" }
    }

    Write-Host "[check] git diff --check"
    & git diff --check
    if ($LASTEXITCODE -ne 0) { throw "git diff --check failed with exit code $LASTEXITCODE" }

    Write-Host "[check] all checks passed"
} finally {
    Pop-Location
}
