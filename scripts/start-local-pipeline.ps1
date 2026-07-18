param(
    [string]$WorkspacePath = (Get-Location).Path,
    [string]$PythonCommand = "python",
    [string]$Out = "db/graph.sqlite",
    [double]$Interval = 0.5
)

$ErrorActionPreference = "Stop"

$workspace = (Resolve-Path $WorkspacePath).Path

if (-not (Get-Command $PythonCommand -ErrorAction SilentlyContinue)) {
    throw "Python command not found: $PythonCommand"
}

$intervalValue = [Math]::Max($Interval, 0.5)

$watchArgs = @("indexer/main.py", "--root", ".", "--out", $Out, "--watch", "--interval", $intervalValue)
$mcpArgs = @("mcp_server.py")

$watchProc = Start-Process -FilePath $PythonCommand -ArgumentList $watchArgs -WorkingDirectory $workspace -WindowStyle Minimized -PassThru
$mcpProc = Start-Process -FilePath $PythonCommand -ArgumentList $mcpArgs -WorkingDirectory $workspace -WindowStyle Minimized -PassThru

$stateDir = Join-Path $workspace ".workflow-graph"
New-Item -ItemType Directory -Path $stateDir -Force | Out-Null
$statePath = Join-Path $stateDir "pipeline-processes.json"

$state = [ordered]@{
    startedAt = (Get-Date).ToString("o")
    workspace = $workspace
    watcher = [ordered]@{
        pid = $watchProc.Id
        command = "$PythonCommand $($watchArgs -join ' ')"
    }
    mcp = [ordered]@{
        pid = $mcpProc.Id
        command = "$PythonCommand $($mcpArgs -join ' ')"
    }
}

$state | ConvertTo-Json -Depth 8 | Set-Content -Encoding UTF8 -Path $statePath

Write-Host "Started local pipeline"
Write-Host "watcher pid=$($watchProc.Id)"
Write-Host "mcp pid=$($mcpProc.Id)"
Write-Host "state file=$statePath"
