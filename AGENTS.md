# Product mission — Developer Work Virtualization Graph

Build a local-first system that turns **any developer work folder** into a living virtual knowledge graph. It must let programmers, their teams, and AI coding assistants understand, navigate, and safely extend work that is scattered across codebases, tools, documents, history, and reusable skills.

This is not merely a code dependency graph and not merely a visualization. It is a developer's navigable knowledge layer: a virtual model of what was built, why it was built, how it has changed, and what tools and skills are needed to work on it.

## What the graph ingests

- Source code in many languages, including application code, SQL schemas/queries, R scripts, shell scripts, infrastructure, and configuration.
- Documentation, notes, Markdown, PDFs, papers, architecture decision records, tickets/exports where authorized, and other project knowledge.
- Images, diagrams, audio, and video when local extraction/transcription is available.
- Development-tool context: Git history, commits, branches, diffs, CI workflows, package manifests, containers, database schemas, editor/agent configuration, and scripts.
- Reusable coding skills, prompts, agent instructions, and tool definitions that explain how work is performed.

## What the graph must enable

1. Virtualize a folder or workspace into connected, inspectable knowledge rather than isolated files.
2. Show factual links, inferred semantic links, and historical links distinctly, always with provenance and confidence.
3. Answer questions such as: *What does this system do? Why was this decision made? Which schema supports this feature? What changed? What will this change affect? Which skill or tool should I use?*
4. Give Cursor, GitHub Copilot, Codex, and compatible assistants scoped, trustworthy context before they search or modify a codebase.
5. Work local-first and preserve user control. Code and private artifacts do not leave the machine for deterministic extraction. Any optional model-backed enrichment is explicit and labeled.
6. Support one project first, then connected histories and knowledge across many projects/workspaces.

## Product model

Every node and edge is typed and attributable:

- `EXTRACTED`: explicitly present in a file, commit, tool configuration, or metadata source.
- `INFERRED`: resolved or semantically related by a deterministic or optional model-backed process.
- `HISTORICAL`: links derived from Git and other time-based records.
- `OPERATIONAL`: links to tools, workflows, agent skills, and runtime/development environments.

Each relationship stores source locations or source records, extraction method, timestamp/version, and confidence where applicable.

## Current phase — Universal graph foundation

The current implementation proves only a small loop: code -> SQLite -> API -> browser. Treat the regex parser and simple SVG page as disposable.

Build the foundation in this order:

1. Versioned graph core with canonical IDs, provenance, content/source metadata, and incremental updates.
2. Deterministic extractors for code, SQL, R, shell, configuration, docs, and Git history.
3. Artifact adapters for PDFs, images, and audio/video, with graceful capability detection.
4. Universal queries: search, explain, path, history, impact, and tool/skill discovery.
5. Browser and VS Code/Cursor/Copilot surfaces plus MCP tools for assistants.

## Guardrails

- Never present inference as a source fact.
- Do not make a specific IDE or assistant a runtime dependency; integrations are first-class adapters.
- Keep raw graph data portable and exportable; SQLite is an implementation detail.
- Build a tested vertical slice across artifact types before adding superficial visual features.
- Update this file whenever the product mission, scope, or current phase changes.

## Working tools

- Codex is the primary implementation agent and reads this file before major work.
- GitHub access supports authorized history/repository workflows and upstream research.
- Cursor and GitHub Copilot are target integrations and optional implementation companions, not the source of truth for product architecture.
