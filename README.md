# Local Code Graph Prototype

Indexes developer-work artifacts into a portable SQLite graph, exposes it locally, and lets editors/assistants query it.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r indexer/requirements.txt
python indexer/main.py --root . --out db/graph.sqlite
.\.venv\Scripts\python -m uvicorn api.server:app --port 3333
```

Open `http://127.0.0.1:3333/docs` for the API. Set `GRAPH_DB` to use another graph database. To index through the API, POST `{ "root": "C:/path/to/repo", "out": "C:/path/to/graph.sqlite" }` to `/index`.

Run `scripts/verify-graph.ps1` to quickly validate that the API is reachable and the graph has non-empty results.

To keep the graph fresh during development, run the indexer in watch mode:

```powershell
python indexer/main.py --root . --out db/graph.sqlite --watch --interval 0.5
```

The indexer now uses file fingerprints for incremental updates: unchanged indexed files are skipped, removed files are pruned, and call edges are recomputed deterministically.

For practical day-to-day setup, generate client config templates and start both background processes:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/bootstrap-mcp-config.ps1 -Client all
powershell -ExecutionPolicy Bypass -File scripts/start-local-pipeline.ps1
```

To stop those background processes later:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop-local-pipeline.ps1
```

## MCP server

The repo now includes a dependency-free stdio MCP server at `mcp_server.py`. It reads the local SQLite graph directly, so it does not require the FastAPI service to be running.

Start it with:

```powershell
python mcp_server.py
```

Expose that command as a stdio MCP server in tools such as Cursor, Codex, or other MCP-capable clients. The current tool surface includes:

- `graph_search`
- `graph_node`
- `graph_neighborhood`
- `graph_history`
- `graph_file_context`
- `graph_impact`
- `graph_explain_change`
- `graph_infra_context`

This is the first pipeline step for assistant integration: agents can now query graph structure, provenance, and local Git history through tools instead of relying only on broad file search.

See `docs/MCP_SETUP.md` for a concrete local pipeline and representative MCP client configuration examples for Cursor, GitHub Copilot, and Codex-style clients.

For the extension, run `npm install` then `npm run compile` inside `vscode-extension`, open that folder in VS Code, and press F5.

## Graph model

`file`, `symbol`, `module`, `config`, `workflow`, `container`, `infrastructure`, `artifact`, `tool`, `history_event`, and `author` nodes are stored in `nodes`. `CONTAINS`, `IMPORTS`, `REFERENCES`, `USES`, `USES_CONFIGMAP`, `USES_SECRET`, `USES_PVC`, `USES_TF_MODULE`, `USES_TF_DATA`, `USES_TF_RESOURCE`, `USES_TF_PROVIDER`, `DEPENDS_ON_TF_MODULE`, `DEPENDS_ON_TF_DATA`, `DEPENDS_ON_TF_RESOURCE`, `DEPENDS_ON_TF_PROVIDER`, deterministic `CALLS`, plus historical `AUTHORED` and `MODIFIED` relationships are stored in `edges`. Node and edge properties include provenance metadata such as extractor, source path, source span, relation class, confidence, and indexing timestamp so the explorer and API can explain where graph facts came from.

Deterministic extraction currently covers:

- Python and JavaScript/TypeScript-family code symbols/imports/calls.
- SQL object declarations (table/view/function/procedure).
- Shell functions and sourced script references.
- Markdown headings and local document links.
- JSON, TOML, YAML, Dockerfile, and workflow/config references.
- GitHub Actions workflows and Docker Compose-style local runtime wiring.
- Kubernetes YAML resources (`apiVersion`/`kind`/`metadata.name`) as infrastructure nodes.
- Terraform/HCL blocks (`resource`, `module`, `data`, `provider`, `variable`, `output`) with source/path references.
