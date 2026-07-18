# MCP Integration Pipeline

This project can now act as a local-first graph pipeline for MCP-capable coding assistants.

## Current pipeline

1. Index the workspace into SQLite.
2. Keep the graph fresh with watch mode.
3. Expose graph tools through the stdio MCP server.
4. Register that MCP server in the coding client.
5. Let the assistant query graph tools before broad file search.

In this repo today:

- Step 1 exists.
- Step 2 exists.
- Step 3 exists.
- Step 4 is configuration work in the client.
- Step 5 still depends on the assistant instructions and client workflow you apply.

## Local commands

Initial build:

```powershell
python indexer/main.py --root . --out db/graph.sqlite
```

Continuous refresh:

```powershell
python indexer/main.py --root . --out db/graph.sqlite --watch --interval 0.5
```

MCP server:

```powershell
python mcp_server.py
```

Optional API/browser explorer:

```powershell
.\.venv\Scripts\python -m uvicorn api.server:app --port 3333
```

Bootstrap client templates:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/bootstrap-mcp-config.ps1 -Client all
```

That generates workspace templates in `mcp-config/`:

- `mcp-config/cursor.mcp.json`
- `mcp-config/copilot.mcp.json`
- `mcp-config/codex.mcp.json`

Start local watcher + MCP server in background:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start-local-pipeline.ps1
```

Stop local watcher + MCP server:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop-local-pipeline.ps1
```

## Use On Any Other VS Code Project

You can keep this repo as a shared tooling workspace and run the pipeline against any target project path.

Start a target project pipeline (index + watcher + MCP + target-specific MCP config files):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start-project-pipeline.ps1 -TargetWorkspacePath "C:/path/to/your/project" -Client all
```

This creates:

- `C:/path/to/your/project/.workflow-graph/graph.sqlite`
- `C:/path/to/your/project/.workflow-graph/pipeline-processes.json`
- `C:/path/to/your/project/.vscode/mcp.json`
- `C:/path/to/your/project/mcp-config/cursor.mcp.json`
- `C:/path/to/your/project/mcp-config/copilot.mcp.json`
- `C:/path/to/your/project/mcp-config/codex.mcp.json`

Stop that target project pipeline later:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop-project-pipeline.ps1 -TargetWorkspacePath "C:/path/to/your/project"
```

For VS Code Copilot, reload the target workspace and it should pick up `.vscode/mcp.json` automatically. You can still use the files in `mcp-config` for manual import or other clients.

## MCP tool surface

The MCP server currently exposes:

- `graph_search`
- `graph_node`
- `graph_neighborhood`
- `graph_history`
- `graph_file_context`
- `graph_impact`
- `graph_explain_change`
- `graph_infra_context`

These tools read the local SQLite graph directly. They do not require the FastAPI service to be running.

`graph_infra_context` now includes Kubernetes-specific relation edges (`USES_CONFIGMAP`, `USES_SECRET`, `USES_PVC`) and Terraform-specific relation edges (`USES_TF_MODULE`, `USES_TF_DATA`, `USES_TF_RESOURCE`, `USES_TF_PROVIDER`, `DEPENDS_ON_TF_MODULE`, `DEPENDS_ON_TF_DATA`, `DEPENDS_ON_TF_RESOURCE`, `DEPENDS_ON_TF_PROVIDER`) when present, in addition to generic `REFERENCES` and `USES`.

## Representative client configuration

Exact MCP configuration paths vary by product version. The examples below show the stdio server shape you need to register.

Shared server definition:

```json
{
  "command": "python",
  "args": ["mcp_server.py"],
  "cwd": "C:/My Work Station/workflow system",
  "env": {
    "GRAPH_DB": "db/graph.sqlite"
  }
}
```

### Cursor-style config

Representative project-local example:

```json
{
  "mcpServers": {
    "workflow-graph": {
      "command": "python",
      "args": ["mcp_server.py"],
      "cwd": "C:/My Work Station/workflow system",
      "env": {
        "GRAPH_DB": "db/graph.sqlite"
      }
    }
  }
}
```

### VS Code / GitHub Copilot-style config

If your VS Code build exposes workspace MCP registration, the same stdio server definition applies. Representative shape:

```json
{
  "servers": {
    "workflow-graph": {
      "type": "stdio",
      "command": "python",
      "args": ["mcp_server.py"],
      "cwd": "C:/My Work Station/workflow system",
      "env": {
        "GRAPH_DB": "db/graph.sqlite"
      }
    }
  }
}
```

If your version does not yet support workspace MCP config files, register the same command through the product's MCP UI/settings instead.

### Codex-style clients

Any MCP-capable Codex host can use the same stdio command, args, cwd, and env values. The registration location depends on the client, but the server process definition stays the same.

## What this enables now

- Agents can ask the graph for file context before opening many files.
- Agents can query neighborhoods and history instead of relying only on keyword search.
- Agents can estimate local impact and ask for a deterministic change explanation before editing.
- The graph can be refreshed automatically during local development with `--watch`, while skipping unchanged files through fingerprint-based incremental indexing.

## What is still missing

- Richer assistant tools such as impact analysis and change explanation.
- First-class docs/SQL/shell/media extraction.
- Client-specific packaged installers and polished onboarding.

## Current deterministic extraction coverage

- Python and JavaScript/TypeScript-family code symbols/imports/calls.
- SQL object declarations (table/view/function/procedure).
- Shell functions and sourced script references.
- Markdown headings and local document links.
- JSON, TOML, YAML, Dockerfile, and workflow/config references.
- GitHub Actions workflows and Docker Compose-style local runtime wiring.
- Kubernetes YAML resources (`apiVersion`/`kind`/`metadata.name`) as infrastructure nodes.
- Terraform/HCL blocks (`resource`, `module`, `data`, `provider`, `variable`, `output`) with source/path references.

Still missing from the mission scope: broader infrastructure adapters plus PDFs/images/audio/video processing.

## Practical recommendation

For daily use, run these two processes locally:

1. Generate and apply one client config from `mcp-config/`.
2. Run `powershell -ExecutionPolicy Bypass -File scripts/start-local-pipeline.ps1`.
3. Stop later with `powershell -ExecutionPolicy Bypass -File scripts/stop-local-pipeline.ps1`.

That is the first viable developer-work graph pipeline in this repo.