param(
    [string]$WorkspacePath = (Get-Location).Path,
    [ValidateSet("cursor", "copilot", "codex", "all")]
    [string]$Client = "all",
    [string]$PythonCommand = "python"
)

$ErrorActionPreference = "Stop"

$workspace = (Resolve-Path $WorkspacePath).Path
$configDir = Join-Path $workspace "mcp-config"
New-Item -ItemType Directory -Path $configDir -Force | Out-Null

$workspaceForJson = $workspace -replace "\\", "/"

$baseServer = [ordered]@{
    command = $PythonCommand
    args = @("mcp_server.py")
    cwd = $workspaceForJson
    env = [ordered]@{
        GRAPH_DB = "db/graph.sqlite"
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

Write-Host "Done. Generated MCP config templates in $configDir"
