# Install the local runtime and model assets for opencode-voice.
# Run from the repository:  powershell -ExecutionPolicy Bypass -File scripts\install.ps1
param(
    [switch]$SkipModels,
    [switch]$SkipCuda,
    [switch]$WithWhisper,
    [ValidateSet("both", "fr", "en")]
    [string]$Languages = "both",
    [ValidateSet("both", "dedicated", "multilingual")]
    [string]$PhononModel = "both",
    [switch]$Test
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$repoHref = $repo -replace "\\", "/"
$downloadSize = "about 400 MB"

function Step([string]$message) {
    Write-Host ("[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $message)
}

Step "repo: $repo"

$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) {
    throw "uv is required. Install it from https://docs.astral.sh/uv/ then rerun this script."
}

Push-Location $repo
try {
    Step "Creating virtual environment and installing packages (Python 3.12, CPU Phonon STT default)"
    $syncArgs = @("sync", "--locked", "--extra", "dev", "--extra", "phonon")
    if ($WithWhisper) { $syncArgs += @("--extra", "whisper") }
    & uv @syncArgs
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed with exit code $LASTEXITCODE" }

    Step "Installing pinned Node check dependencies"
    # Node 22's npm.ps1 shim mis-parses "& npm ci" in PowerShell 7 and passes "pm" as the command.
    # Call the npm.cmd shim instead.
    $npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $npm) { $npm = Get-Command npm -ErrorAction SilentlyContinue }
    if (-not $npm) { throw "npm is required for the TypeScript check. Install Node.js 22.19 or newer first." }
    & $npm.Source ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw "npm ci failed with exit code $LASTEXITCODE" }

    $python = Join-Path $repo ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $python)) { throw "virtual environment python not found: $python" }
    $pythonw = Join-Path $repo ".venv\Scripts\pythonw.exe"
    if (-not (Test-Path -LiteralPath $pythonw)) { throw "windowless pythonw.exe not found: $pythonw. Reinstall the Python 3.12 runtime." }

    if (-not $SkipModels) {
        $extra = if ($WithWhisper) { " Whisper adds about 1.6 GB, and CUDA adds about 1.6 GB when an NVIDIA GPU is present." } else { "" }
        Step "Downloading Phonon 40m TTS models ($downloadSize).$extra The Phonon TTS models are gated under CC BY-NC 4.0 and need accepted terms plus Hugging Face login."
        $env:PYTHONIOENCODING = "utf-8"
        $downloadArgs = @("--phonon", "--languages", $Languages, "--phonon-model", $PhononModel)
        if ($WithWhisper) {
            $downloadArgs += "--whisper"
            if (-not $SkipCuda) { $downloadArgs += "--cuda" }
        }
        & $python (Join-Path $repo "scripts\download_assets.py") @downloadArgs
        if ($LASTEXITCODE -ne 0) { throw "asset download failed with exit code $LASTEXITCODE" }
        Step "Installing pinned Phonon-2.5 CPU STT model and tinylid assets"
        & (Join-Path $repo "scripts\install-phonon-stt.ps1")
    } else {
        Step "Skipping model downloads (-SkipModels)"
    }

    if ($Test) {
        Step "Running unit and local model tests (the paid OpenCode contract test is excluded)"
        & $python -m pytest -q -m "not manual and not opencode"
        if ($LASTEXITCODE -ne 0) { throw "pytest failed with exit code $LASTEXITCODE" }
    }
} finally {
    Pop-Location
}

Step "Done"
Write-Host ""
Write-Host "Default STT engine: Phonon-2.5 on CPU (sttEngine=phonon). Whisper is optional with -WithWhisper."
Write-Host ""
if ($Languages -ne "both" -or $PhononModel -ne "both") {
    $languageList = if ($Languages -eq "both") { '["fr", "en"]' } else { '["' + $Languages + '"]' }
    Write-Host "Set the voice config to match the installed models (~/.config/opencode/voice/config.json):"
    Write-Host "  `"languages`": $languageList"
    if ($PhononModel -eq "multilingual") { Write-Host "  `"phononModel`": `"multilingual`"" }
    if ($PhononModel -eq "dedicated") { Write-Host "  `"phononModel`": `"dedicated`"" }
    Write-Host "The daemon needs the voices of every configured language, so install every language you enable."
    Write-Host ""
}
Write-Host "Register the plugin in both opencode configs if not already present:"
Write-Host "  ~/.config/opencode/cli.json     `"plugins`": [ { `"package`": `"$repoHref`", `"options`": { `"repoDir`": `"$repoHref`", `"port`": 8765 } } ]"
Write-Host "  ~/.config/opencode/opencode.jsonc `"plugins`": [ { `"package`": `"$repoHref`", `"options`": { `"repoDir`": `"$repoHref`" } } ]"
Write-Host ""
Write-Host "Then reload or reopen the TUI and OpenCode Desktop."
Write-Host "TUI: F9 or /voice toggles voice mode; /dictate, /voice-mic, /voice-output, /voice-voice, /voice-speed."
Write-Host "Desktop: Voice pill above the composer, mod+shift+space, and Settings > Voice."
