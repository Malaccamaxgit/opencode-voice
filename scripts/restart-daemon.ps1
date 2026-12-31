# Restart the running opencode-voice daemon so it loads the current code.
# A daemon that started before a source edit keeps running the old code.
param(
    [switch]$DryRun,
    [int]$WaitSeconds = 15
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $repo ".venv\Scripts\pythonw.exe"

function Step([string]$message) {
    Write-Host ("[restart] {0}" -f $message)
}

function Get-VoiceDaemonRoots {
    $processes = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'")
    $matched = @()
    foreach ($process in $processes) {
        $command = [string]$process.CommandLine
        $executable = [string]$process.ExecutablePath
        if ($command -notmatch '(^|\s)-m\s+daemon(\s|$)') { continue }
        $isRepo = ($executable -and ($executable -ieq $pythonw)) -or
            ($command -match '(?i)opencode-voice[\\/]\.venv[\\/]Scripts[\\/]pythonw\.exe')
        if ($isRepo) { $matched += $process }
    }
    $matchedIds = @($matched | ForEach-Object { [int]$_.ProcessId })
    foreach ($process in $matched) {
        if ($matchedIds -contains [int]$process.ParentProcessId) { continue }
        $process
    }
}

$roots = @(Get-VoiceDaemonRoots)
if ($roots.Count -eq 0) {
    Step "no running voice daemon for $repo; the next voice start loads the current code"
    exit 0
}

foreach ($root in $roots) {
    Step ("found daemon pid={0} started={1:yyyy-MM-dd HH:mm:ss}" -f $root.ProcessId, $root.CreationDate)
}
if ($DryRun) {
    Step "dry run; nothing stopped"
    exit 0
}

$killedAt = Get-Date
foreach ($root in $roots) {
    & taskkill.exe /PID $root.ProcessId /T /F | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "taskkill failed for pid $($root.ProcessId)" }
}
Step "stopped; waiting up to $WaitSeconds s for a new daemon"

$deadline = (Get-Date).AddSeconds($WaitSeconds)
$new = @()
do {
    Start-Sleep -Milliseconds 500
    $new = @(Get-VoiceDaemonRoots | Where-Object { $_.CreationDate -gt $killedAt })
} while ($new.Count -eq 0 -and (Get-Date) -lt $deadline)

if ($new.Count -eq 0) {
    Step "daemon stopped; the next voice start loads the current code"
    exit 0
}
foreach ($process in $new) {
    Step ("new daemon pid={0} started={1:yyyy-MM-dd HH:mm:ss}" -f $process.ProcessId, $process.CreationDate)
}
