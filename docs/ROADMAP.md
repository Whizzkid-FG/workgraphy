# Developer Work Virtualization Graph Roadmap

## North star

Turn any developer work folder into a private, queryable virtual knowledge graph across code, SQL schemas, R scripts, shell scripts, documentation, papers, images, videos, tools, skills, and history. A programmer or coding assistant should be able to recover trusted context across an entire body of work, not just a single file, and use it safely in editors such as Cursor and GitHub Copilot.

## Milestone 1 — Universal graph core

- Versioned graph schema, canonical artifact IDs, source spans, provenance, timestamps, and confidence.
- Local artifact registry and content fingerprints for incremental re-indexing.
- Typed node families: artifact, code symbol, data/schema, document concept, media segment, history event, tool, workflow, and skill.
- Typed edge families: structural, semantic, historical, and operational.

**Done when:** a small mixed workspace can be indexed reproducibly and every graph item identifies where it came from.

## Milestone 2 — Deterministic developer-work extraction

- Tree-sitter extractors for code, SQL, R, shell, configuration, and infrastructure files.
- Markdown/docs extraction, package/CI/container configuration, and Git commit/diff/branch ingestion.
- Calls, imports, references, schema relationships, workflow/tool links, and commit-to-artifact links.

**Done when:** the system can explain code, a database schema, a shell workflow, and their history from one local workspace.

## Milestone 3 — Rich knowledge artifacts

- PDFs/papers, diagram/image metadata and OCR, audio/video transcription and segment links when locally supported.
- Optional model-backed semantic extraction with explicit consent, provider metadata, and `INFERRED` provenance.
- Decision and rationale extraction from notes, ADRs, and commit messages.

**Done when:** a design document, diagram, and implementation can be navigated as one connected story.

## Milestone 4 — Human graph experience

- Search, explain, path, history, impact, and tool/skill discovery APIs.
- Interactive graph explorer that remains useful for large workspaces: filtering, communities, timelines, source previews, and deep links.
- Workspace/project dashboard and portable graph export.

**Done when:** a developer can understand a system and its evolution without manually reconstructing context from many tools.

## Milestone 5 — Assistant and editor intelligence

- MCP server that gives agents scoped graph context and provenance-aware answers.
- VS Code, Cursor, and GitHub Copilot integration adapters for navigation, impact, and skill/tool recommendations.
- Durable guidance that makes assistants query the graph before broad file search; optional post-commit/watch updates.

**Done when:** an assistant can use the developer's accumulated work knowledge safely and transparently across projects.
