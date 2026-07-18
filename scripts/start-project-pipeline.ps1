param(
    [Parameter(Mandatory = $true)]
    [string]$TargetWorkspacePath,
    [string]$ToolingWorkspacePath = "",
    [string]$PythonCommand = "python",
    [ValidateSet("cursor", "copilot", "codex", "all")]
    [string]$Client = "all",
    [double]$Interval = 1.0
)

$ErrorActionPreference = "Stop"

$target = (Resolve-Path $TargetWorkspacePath).Path
if ([string]::IsNullOrWhiteSpace($ToolingWorkspacePath)) {
    $ToolingWorkspacePath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
}
$tooling = (Resolve-Path $ToolingWorkspacePath).Path

if (-not (Get-Command $PythonCommand -ErrorAction SilentlyContinue)) {
    throw "Python command not found: $PythonCommand"
}
$pythonExecutable = (Get-Command $PythonCommand).Source

$indexerPath = Join-Path $tooling "indexer/main.py"
$mcpPath = Join-Path $tooling "mcp_server.py"
if (-not (Test-Path $indexerPath)) {
    throw "Indexer not found: $indexerPath"
}
if (-not (Test-Path $mcpPath)) {
    throw "MCP server not found: $mcpPath"
}

$graphDir = Join-Path $target ".workflow-graph"
New-Item -ItemType Directory -Path $graphDir -Force | Out-Null
$graphDb = Join-Path $graphDir "graph.sqlite"

# Initial build so MCP has data immediately.
& $pythonExecutable $indexerPath --root $target --out $graphDb

$intervalValue = [Math]::Max($Interval, 0.5)
$watchArgs = @($indexerPath, "--root", $target, "--out", $graphDb, "--watch", "--interval", $intervalValue)
$watchProc = Start-Process -FilePath $pythonExecutable -ArgumentList $watchArgs -WorkingDirectory $tooling -WindowStyle Minimized -PassThru

$mcpCommand = "`$env:GRAPH_DB = '$graphDb'; & '$pythonExecutable' '$mcpPath'"
$mcpProc = Start-Process -FilePath "powershell" -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", $mcpCommand) -WorkingDirectory $tooling -WindowStyle Minimized -PassThru

$targetForJson = $target -replace "\\", "/"
$toolingForJson = $tooling -replace "\\", "/"
$graphDbForJson = $graphDb -replace "\\", "/"
$configDir = Join-Path $target "mcp-config"
New-Item -ItemType Directory -Path $configDir -Force | Out-Null
$vscodeDir = Join-Path $target ".vscode"
New-Item -ItemType Directory -Path $vscodeDir -Force | Out-Null

$baseServer = [ordered]@{
    command = $pythonExecutable
    args = @("mcp_server.py")
    cwd = $toolingForJson
    env = [ordered]@{
        GRAPH_DB = $graphDbForJson
    }
}

function Write-JsonFile {
    param(
        [string]$Path,
        [hashtable]$Payload
    )
    $Payload | ConvertTo-Json -Depth 12 | Set-Content -Encoding UTF8 -Path $Path
    Write-Host "Wrote $Path"
}

if ($Client -in @("cursor", "all")) {
    $cursor = [ordered]@{
        mcpServers = [ordered]@{
            "workflow-graph" = $baseServer
        }
    }
    Write-JsonFile -Path (Join-Path $configDir "cursor.mcp.json") -Payload $cursor
}

if ($Client -in @("copilot", "all")) {
    $copilotServer = [ordered]@{
        type = "stdio"
        command = $baseServer.command
        args = $baseServer.args
        cwd = $baseServer.cwd
        env = $baseServer.env
    }
    $copilot = [ordered]@{
        servers = [ordered]@{
            "workflow-graph" = $copilotServer
        }
    }
    Write-JsonFile -Path (Join-Path $configDir "copilot.mcp.json") -Payload $copilot

    $vscodeMcp = [ordered]@{
        servers = [ordered]@{
            "workflow-graph" = $copilotServer
        }
    }
    Write-JsonFile -Path (Join-Path $vscodeDir "mcp.json") -Payload $vscodeMcp
}

if ($Client -in @("codex", "all")) {
    $codexServer = [ordered]@{
        transport = "stdio"
        command = $baseServer.command
        args = $baseServer.args
        cwd = $baseServer.cwd
        env = $baseServer.env
    }
    $codex = [ordered]@{
        mcpServers = [ordered]@{
            "workflow-graph" = $codexServer
        }
    }
    Write-JsonFile -Path (Join-Path $configDir "codex.mcp.json") -Payload $codex
}

$statePath = Join-Path $graphDir "pipeline-processes.json"
$state = [ordered]@{
    startedAt = (Get-Date).ToString("o")
    targetWorkspace = $target
    toolingWorkspace = $tooling
    graphDb = $graphDb
    watcher = [ordered]@{
        pid = $watchProc.Id
        command = "$pythonExecutable $($watchArgs -join ' ')"
    }
    mcp = [ordered]@{
        pid = $mcpProc.Id
        command = "powershell -NoProfile -ExecutionPolicy Bypass -Command $mcpCommand"
    }
}
$state | ConvertTo-Json -Depth 8 | Set-Content -Encoding UTF8 -Path $statePath

Write-Host "Started project pipeline"
Write-Host "target=$target"
Write-Host "tooling=$tooling"
Write-Host "graph=$graphDb"
Write-Host "watcher pid=$($watchProc.Id)"
Write-Host "mcp pid=$($mcpProc.Id)"
Write-Host "state file=$statePath"
Write-Host "mcp config dir=$configDir"
Write-Host "vscode mcp file=$(Join-Path $vscodeDir 'mcp.json')"
