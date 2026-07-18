param(
    [string]$WorkspacePath = (Get-Location).Path
)

$ErrorActionPreference = "Stop"

$workspace = (Resolve-Path $WorkspacePath).Path
$statePath = Join-Path (Join-Path $workspace ".workflow-graph") "pipeline-processes.json"

if (-not (Test-Path $statePath)) {
    Write-Host "No pipeline state file found at $statePath"
    exit 0
}

$state = Get-Content -Raw -Path $statePath | ConvertFrom-Json

foreach ($entry in @($state.watcher, $state.mcp)) {
    if (-not $entry -or -not $entry.pid) {
        continue
    }
    $pidValue = [int]$entry.pid
    $process = Get-Process -Id $pidValue -ErrorAction SilentlyContinue
    if ($process) {
        Stop-Process -Id $pidValue -Force
        Write-Host "Stopped pid=$pidValue"
    }
}

Remove-Item -Path $statePath -Force
Write-Host "Stopped local pipeline and removed state file"
