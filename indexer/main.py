from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import time

try:
    from .graph_store import GraphStore
    from .parser import IGNORED_DIRS, SUPPORTED_SUFFIXES, parse_files
except ImportError:
    from graph_store import GraphStore
    from parser import IGNORED_DIRS, SUPPORTED_SUFFIXES, parse_files


def _git_history(root: str) -> list[dict[str, object]]:
    def run_git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=False)

    inside = run_git("rev-parse", "--is-inside-work-tree")
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return []

    head = run_git("rev-parse", "--verify", "HEAD")
    if head.returncode != 0:
        return []

    log = run_git(
        "log",
        "--date=iso-strict",
        "--pretty=format:__COMMIT__%n%H%x1f%an%x1f%ae%x1f%aI%x1f%s",
        "--name-only",
        "--no-renames",
    )
    if log.returncode != 0:
        return []

    commits: list[dict[str, object]] = []
    current: list[str] = []
    for raw_line in log.stdout.splitlines():
        line = raw_line.rstrip()
        if line == "__COMMIT__":
            if current:
                metadata = current[0].split("\x1f")
                if len(metadata) == 5:
                    sha, author_name, author_email, authored_at, subject = metadata
                    commits.append({
                        "sha": sha,
                        "author_name": author_name,
                        "author_email": author_email,
                        "authored_at": authored_at,
                        "subject": subject,
                        "paths": [entry for entry in current[1:] if entry],
                    })
            current = []
            continue
        current.append(line)
    if current:
        metadata = current[0].split("\x1f")
        if len(metadata) == 5:
            sha, author_name, author_email, authored_at, subject = metadata
            commits.append({
                "sha": sha,
                "author_name": author_name,
                "author_email": author_email,
                "authored_at": authored_at,
                "subject": subject,
                "paths": [entry for entry in current[1:] if entry],
            })
    return commits


def _git_head(root: str) -> str:
    result = subprocess.run(["git", "-C", root, "rev-parse", "--verify", "HEAD"], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        return "NO_COMMITS"
    return result.stdout.strip()


def _workspace_fingerprint(root: str) -> tuple[str, tuple[tuple[str, int], ...]]:
    root_path = Path(root).resolve()
    files: list[tuple[str, int]] = []
    for dirpath, dirs, filenames in os.walk(root_path):
        dirs[:] = [directory for directory in dirs if directory not in IGNORED_DIRS]
        for filename in filenames:
            file_path = Path(dirpath, filename)
            if file_path.suffix.lower() not in SUPPORTED_SUFFIXES:
                continue
            try:
                stat = file_path.stat()
            except OSError:
                continue
            files.append((file_path.relative_to(root_path).as_posix(), stat.st_mtime_ns))
    files.sort()
    return _git_head(root), tuple(files)

def build_index(root: str, out: str) -> None:
    store = GraphStore(out)
    root_resolved = Path(root).resolve()
    existing = store.artifact_fingerprints()
    seen_paths: set[str] = set()
    changed_files = 0
    skipped_files = 0
    total_files = 0
    indexed_at = datetime.now(timezone.utc).isoformat()

    def provenance(kind: str, path: str, *, line: int | None = None, end_line: int | None = None, extractor: str, relation_class: str = "structural") -> dict[str, object]:
        payload: dict[str, object] = {
            "kind": kind,
            "source_type": "EXTRACTED",
            "relation_class": relation_class,
            "extractor": extractor,
            "path": path,
            "indexed_at": indexed_at,
            "confidence": 1.0 if extractor != "regex-js" else 0.7,
        }
        if line is not None:
            payload["line"] = line
        if end_line is not None:
            payload["end_line"] = end_line
        return payload

    parsed_files = list(parse_files(root))
    all_paths = {parsed.path for parsed in parsed_files}

    def resolve_local_path(source_path: str, reference: str) -> str | None:
        candidate = Path(reference.strip())
        if not reference or reference.startswith(("http://", "https://", "git@")):
            return None
        if candidate.is_absolute():
            try:
                return candidate.relative_to(root_resolved).as_posix()
            except ValueError:
                return None
        if reference.startswith(("./", "../")) or "/" in reference or "\\" in reference:
            source_dir = Path(source_path).parent
            resolved = (root_resolved / source_dir / candidate).resolve()
            try:
                return resolved.relative_to(root_resolved).as_posix()
            except ValueError:
                return None
        return None

    config_pending: list[tuple[str, list[dict[str, object]], str]] = []

    for parsed in parsed_files:
        total_files += 1
        seen_paths.add(parsed.path)
        if existing.get(parsed.path) == parsed.fingerprint:
            skipped_files += 1
            continue

        store.remove_artifact(parsed.path)
        changed_files += 1
        file_id = f"file:{parsed.path}"
        store.add_node(file_id, "file", {
            "path": parsed.path,
            "language": parsed.language,
            "ast_preview": parsed.preview,
            "line_count": parsed.line_count,
            "provenance": provenance("artifact", parsed.path, line=1, end_line=parsed.line_count, extractor=parsed.extractor),
        })
        store.upsert_artifact(parsed.path, parsed.fingerprint, indexed_at)
        for imported in parsed.imports:
            module_id = f"module:{imported}"
            store.add_node(module_id, "module", {
                "name": imported,
                "provenance": provenance("symbolic-reference", parsed.path, extractor=parsed.extractor, relation_class="operational"),
            })
            store.add_edge(file_id, module_id, "IMPORTS", {
                "provenance": provenance("edge", parsed.path, extractor=parsed.extractor, relation_class="operational")
            })
        for symbol in parsed.symbols:
            symbol_id = f"{parsed.path}:{symbol.name}"
            store.add_node(symbol_id, "symbol", {
                "name": symbol.name,
                "kind": symbol.kind,
                "file": parsed.path,
                "line": symbol.line,
                "end_line": symbol.end_line,
                "calls": [{"name": call.name, "line": call.line} for call in symbol.calls],
                "provenance": provenance("symbol", parsed.path, line=symbol.line, end_line=symbol.end_line, extractor=parsed.extractor),
            })
            store.add_edge(file_id, symbol_id, "CONTAINS", {
                "provenance": provenance("edge", parsed.path, line=symbol.line, end_line=symbol.end_line, extractor=parsed.extractor)
            })
        for index, config_item in enumerate(parsed.config_items, start=1):
            config_id = f"config:{parsed.path}:{config_item.kind}:{index}:{config_item.name}"
            node_type = config_item.kind if config_item.kind in {"workflow", "container", "infrastructure"} else "config"
            store.add_node(config_id, node_type, {
                "name": config_item.name,
                "kind": config_item.kind,
                "file": parsed.path,
                "line": config_item.line,
                "end_line": config_item.end_line,
                "refs": [{"target": ref.target, "kind": ref.kind, "line": ref.line} for ref in config_item.refs],
                "provenance": provenance("config", parsed.path, line=config_item.line, end_line=config_item.end_line, extractor=parsed.extractor, relation_class="operational"),
            })
            store.add_edge(file_id, config_id, "CONTAINS", {
                "provenance": provenance("edge", parsed.path, line=config_item.line, end_line=config_item.end_line, extractor=parsed.extractor, relation_class="operational")
            })
            config_pending.append((config_id, [{"target": ref.target, "kind": ref.kind, "line": ref.line} for ref in config_item.refs], parsed.path))

    removed_paths = set(existing.keys()) - seen_paths
    for removed_path in removed_paths:
        store.remove_artifact(removed_path)

    store.clear_edges_by_label("CALLS")
    symbols_by_name: dict[str, list[dict[str, object]]] = {}
    symbols = store.symbols()
    for symbol in symbols:
        props = symbol["props"]
        name = props.get("name")
        if not name:
            continue
        symbols_by_name.setdefault(str(name), []).append(symbol)

    for symbol in symbols:
        source = symbol["id"]
        props = symbol["props"]
        file_path = str(props.get("file", ""))
        for call in props.get("calls", []):
            called_name = str(call.get("name", ""))
            line = int(call.get("line", props.get("line", 1)))
            if not called_name:
                continue
            for target in symbols_by_name.get(called_name, []):
                target_id = str(target["id"])
                if target_id != source:
                    store.add_edge(source, target_id, "CALLS", {
                        "provenance": provenance("edge", file_path, line=line, end_line=line, extractor="symbol-call-resolution", relation_class="semantic")
                    })

    k8s_resource_index: dict[str, list[str]] = {}
    infra_rows = store.conn.execute("SELECT id,props FROM nodes WHERE type='infrastructure'").fetchall()
    infra_name_index: dict[str, list[str]] = {}
    for row in infra_rows:
        props = json.loads(row[1])
        name = str(props.get("name", ""))
        if name:
            infra_name_index.setdefault(name.lower(), []).append(str(row[0]))
        if "/" not in name:
            continue
        kind_part, _, resource_part = name.partition("/")
        if not resource_part:
            continue
        k8s_resource_index.setdefault(f"{kind_part.lower()}:{resource_part}", []).append(str(row[0]))

    for config_id, refs, source_path in config_pending:
        for ref in refs:
            target = str(ref.get("target", ""))
            kind = str(ref.get("kind", "artifact"))
            line = int(ref.get("line", 1))
            if not target:
                continue

            if kind in {"k8s_configmap", "k8s_secret", "k8s_pvc"}:
                edge_label = {
                    "k8s_configmap": "USES_CONFIGMAP",
                    "k8s_secret": "USES_SECRET",
                    "k8s_pvc": "USES_PVC",
                }[kind]
                target_kind = {
                    "k8s_configmap": "configmap",
                    "k8s_secret": "secret",
                    "k8s_pvc": "persistentvolumeclaim",
                }[kind]
                matched_ids = k8s_resource_index.get(f"{target_kind}:{target}", [])

                if matched_ids:
                    for matched_id in matched_ids:
                        store.add_edge(config_id, matched_id, edge_label, {
                            "provenance": provenance("edge", source_path, line=line, end_line=line, extractor="k8s-relation-resolution", relation_class="semantic")
                        })
                else:
                    unresolved_id = f"k8s-resource:{target_kind}:{target}"
                    display_kind = {
                        "configmap": "ConfigMap",
                        "secret": "Secret",
                        "persistentvolumeclaim": "PersistentVolumeClaim",
                    }[target_kind]
                    store.add_node(unresolved_id, "infrastructure", {
                        "name": f"{display_kind}/{target}",
                        "kind": "infrastructure",
                        "virtual": True,
                        "provenance": provenance("infrastructure", source_path, line=line, end_line=line, extractor="k8s-relation-resolution", relation_class="semantic"),
                    })
                    store.add_edge(config_id, unresolved_id, edge_label, {
                        "provenance": provenance("edge", source_path, line=line, end_line=line, extractor="k8s-relation-resolution", relation_class="semantic")
                    })
                continue

            if kind in {"tf_module", "tf_data", "tf_resource", "tf_provider"}:
                edge_label = {
                    "tf_module": "USES_TF_MODULE",
                    "tf_data": "USES_TF_DATA",
                    "tf_resource": "USES_TF_RESOURCE",
                    "tf_provider": "USES_TF_PROVIDER",
                }[kind]
                normalized = target.strip().lower()
                matched_ids = infra_name_index.get(normalized, [])

                if matched_ids:
                    for matched_id in matched_ids:
                        store.add_edge(config_id, matched_id, edge_label, {
                            "provenance": provenance("edge", source_path, line=line, end_line=line, extractor="terraform-relation-resolution", relation_class="semantic")
                        })
                else:
                    unresolved_id = f"tf-resource:{normalized}"
                    store.add_node(unresolved_id, "infrastructure", {
                        "name": target,
                        "kind": "infrastructure",
                        "virtual": True,
                        "provenance": provenance("infrastructure", source_path, line=line, end_line=line, extractor="terraform-relation-resolution", relation_class="semantic"),
                    })
                    store.add_edge(config_id, unresolved_id, edge_label, {
                        "provenance": provenance("edge", source_path, line=line, end_line=line, extractor="terraform-relation-resolution", relation_class="semantic")
                    })
                continue

            if kind in {"tf_depends_on_module", "tf_depends_on_data", "tf_depends_on_resource", "tf_depends_on_provider"}:
                edge_label = {
                    "tf_depends_on_module": "DEPENDS_ON_TF_MODULE",
                    "tf_depends_on_data": "DEPENDS_ON_TF_DATA",
                    "tf_depends_on_resource": "DEPENDS_ON_TF_RESOURCE",
                    "tf_depends_on_provider": "DEPENDS_ON_TF_PROVIDER",
                }[kind]
                normalized = target.strip().lower()
                matched_ids = infra_name_index.get(normalized, [])

                if matched_ids:
                    for matched_id in matched_ids:
                        store.add_edge(config_id, matched_id, edge_label, {
                            "provenance": provenance("edge", source_path, line=line, end_line=line, extractor="terraform-depends-resolution", relation_class="semantic")
                        })
                else:
                    unresolved_id = f"tf-resource:{normalized}"
                    store.add_node(unresolved_id, "infrastructure", {
                        "name": target,
                        "kind": "infrastructure",
                        "virtual": True,
                        "provenance": provenance("infrastructure", source_path, line=line, end_line=line, extractor="terraform-depends-resolution", relation_class="semantic"),
                    })
                    store.add_edge(config_id, unresolved_id, edge_label, {
                        "provenance": provenance("edge", source_path, line=line, end_line=line, extractor="terraform-depends-resolution", relation_class="semantic")
                    })
                continue

            if kind == "tool":
                tool_id = f"tool:{target}"
                store.add_node(tool_id, "tool", {
                    "name": target,
                    "provenance": provenance("tool", source_path, line=line, end_line=line, extractor="config-parser", relation_class="operational"),
                })
                store.add_edge(config_id, tool_id, "USES", {
                    "provenance": provenance("edge", source_path, line=line, end_line=line, extractor="config-parser", relation_class="operational")
                })
                continue

            resolved_path = resolve_local_path(source_path, target)
            if resolved_path and resolved_path in all_paths:
                ref_id = f"file:{resolved_path}"
                store.add_edge(config_id, ref_id, "REFERENCES", {
                    "provenance": provenance("edge", source_path, line=line, end_line=line, extractor="config-parser", relation_class="semantic")
                })
            elif resolved_path:
                artifact_id = f"artifact:{resolved_path}"
                store.add_node(artifact_id, "artifact", {
                    "path": resolved_path,
                    "name": Path(resolved_path).name,
                    "kind": "local_reference",
                    "provenance": provenance("artifact", source_path, line=line, end_line=line, extractor="config-parser", relation_class="semantic"),
                })
                store.add_edge(config_id, artifact_id, "REFERENCES", {
                    "provenance": provenance("edge", source_path, line=line, end_line=line, extractor="config-parser", relation_class="semantic")
                })

    for commit in _git_history(root):
        commit_id = f"history:{commit['sha']}"
        author_id = f"author:{commit['author_email']}"
        store.add_node(commit_id, "history_event", {
            "name": commit["subject"],
            "sha": commit["sha"],
            "short_sha": str(commit["sha"])[:7],
            "author": commit["author_name"],
            "email": commit["author_email"],
            "committed_at": commit["authored_at"],
            "provenance": {
                "kind": "history-event",
                "source_type": "HISTORICAL",
                "relation_class": "historical",
                "extractor": "git-log",
                "path": ".git",
                "indexed_at": indexed_at,
                "confidence": 1.0,
            },
        })
        store.add_node(author_id, "author", {
            "name": commit["author_name"],
            "email": commit["author_email"],
            "provenance": {
                "kind": "author",
                "source_type": "HISTORICAL",
                "relation_class": "historical",
                "extractor": "git-log",
                "path": ".git",
                "indexed_at": indexed_at,
                "confidence": 1.0,
            },
        })
        store.add_edge(author_id, commit_id, "AUTHORED", {
            "provenance": {
                "kind": "edge",
                "source_type": "HISTORICAL",
                "relation_class": "historical",
                "extractor": "git-log",
                "path": ".git",
                "indexed_at": indexed_at,
                "confidence": 1.0,
            },
        })
        for changed_path in commit["paths"]:
            file_id = f"file:{changed_path}"
            store.add_node(file_id, "file", {
                "path": changed_path,
                "language": Path(str(changed_path)).suffix.lstrip(".") or "unknown",
                "ast_preview": "",
                "history_only": True,
                "provenance": {
                    "kind": "artifact",
                    "source_type": "HISTORICAL",
                    "relation_class": "historical",
                    "extractor": "git-log",
                    "path": changed_path,
                    "indexed_at": indexed_at,
                    "confidence": 1.0,
                },
            })
            store.add_edge(commit_id, file_id, "MODIFIED", {
                "provenance": {
                    "kind": "edge",
                    "source_type": "HISTORICAL",
                    "relation_class": "historical",
                    "extractor": "git-log",
                    "path": changed_path,
                    "indexed_at": indexed_at,
                    "confidence": 1.0,
                },
            })
    store.commit()
    store.close()
    print(
        f"Indexed {total_files} files ({changed_files} updated, {skipped_files} unchanged, {len(removed_paths)} removed) into {Path(out).resolve()}"
    )


def main(root: str, out: str, watch: bool = False, interval: float = 2.0) -> None:
    build_index(root, out)
    if not watch:
        return

    last_fingerprint = _workspace_fingerprint(root)
    print(f"Watching {Path(root).resolve()} for source or Git changes every {interval:.1f}s")
    try:
        while True:
            time.sleep(interval)
            current_fingerprint = _workspace_fingerprint(root)
            if current_fingerprint != last_fingerprint:
                build_index(root, out)
                last_fingerprint = current_fingerprint
    except KeyboardInterrupt:
        print("Stopped watch mode")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build a local code graph")
    parser.add_argument("--root", required=True, help="Repository to index")
    parser.add_argument("--out", required=True, help="SQLite graph output path")
    parser.add_argument("--watch", action="store_true", help="Watch indexed source files and Git HEAD for changes, then rebuild automatically")
    parser.add_argument("--interval", type=float, default=2.0, help="Watch poll interval in seconds (default: 2.0)")
    args = parser.parse_args()
    main(args.root, args.out, watch=args.watch, interval=max(args.interval, 0.5))
