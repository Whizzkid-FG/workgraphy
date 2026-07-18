from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any


PROTOCOL_VERSION = "2024-11-05"
DEFAULT_DB = os.environ.get("GRAPH_DB", "db/graph.sqlite")


def _error(code: int, message: str, request_id: Any = None) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _result(payload: Any, request_id: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": payload}


def _read_message() -> dict[str, Any] | None:
    content_length: int | None = None
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            break
        key, _, value = line.decode("utf-8").partition(":")
        if key.lower() == "content-length":
            content_length = int(value.strip())
    if content_length is None:
        raise ValueError("Missing Content-Length header")
    body = sys.stdin.buffer.read(content_length)
    return json.loads(body.decode("utf-8"))


def _write_message(message: dict[str, Any]) -> None:
    payload = json.dumps(message, ensure_ascii=True).encode("utf-8")
    sys.stdout.buffer.write(f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii"))
    sys.stdout.buffer.write(payload)
    sys.stdout.buffer.flush()


class GraphMCPServer:
    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)

    def _connection(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError(f"Graph database not found: {self.db_path}")
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _node_from_row(self, row: sqlite3.Row) -> dict[str, Any]:
        return {"id": row["id"], "type": row["type"], "props": json.loads(row["props"])}

    def _edge_from_row(self, row: sqlite3.Row) -> dict[str, Any]:
        return {"src": row["src"], "dst": row["dst"], "label": row["label"], "props": json.loads(row["props"])}

    def _node_lookup(self, conn: sqlite3.Connection, node_id: str) -> dict[str, Any]:
        row = conn.execute("SELECT id,type,props FROM nodes WHERE id=?", (node_id,)).fetchone()
        if not row:
            raise KeyError(f"Node not found: {node_id}")
        return self._node_from_row(row)

    def _normalize_target(self, arguments: dict[str, Any]) -> str:
        if arguments.get("node_id"):
            return str(arguments["node_id"])
        if arguments.get("path"):
            return f"file:{arguments['path']}"
        raise KeyError("Expected either 'node_id' or 'path'")

    def _edge_summary(self, edges: list[dict[str, Any]]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for edge in edges:
            counts[edge["label"]] = counts.get(edge["label"], 0) + 1
        return counts

    def _display_name(self, node: dict[str, Any]) -> str:
        props = node["props"]
        return str(props.get("name") or props.get("path") or props.get("file") or node["id"])

    def initialize(self) -> dict[str, Any]:
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "workflow-graph-mcp", "version": "0.1.0"},
            "instructions": "Use graph tools before broad file search when you need scoped workspace structure, provenance, or history context.",
        }

    def tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "graph_search",
                "description": "Search graph nodes by natural language or symbol/file terms.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "q": {"type": "string", "description": "Search query"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                    },
                    "required": ["q"],
                },
            },
            {
                "name": "graph_node",
                "description": "Fetch one graph node with provenance-rich metadata.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"node_id": {"type": "string"}},
                    "required": ["node_id"],
                },
            },
            {
                "name": "graph_neighborhood",
                "description": "Return a node neighborhood with connected nodes and edges.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "node_id": {"type": "string"},
                        "depth": {"type": "integer", "minimum": 1, "maximum": 2, "default": 1},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
                    },
                    "required": ["node_id"],
                },
            },
            {
                "name": "graph_history",
                "description": "Return historical commit nodes, optionally filtered by changed file path.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Optional relative file path filter"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                    },
                },
            },
            {
                "name": "graph_file_context",
                "description": "Return a compact context packet for a file including symbols, imports, and recent history.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative file path, such as api/server.py"},
                        "history_limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
                    },
                    "required": ["path"],
                },
            },
            {
                "name": "graph_impact",
                "description": "Estimate what may be affected by a file or node by returning connected symbols, files, and edge summaries.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative file path, such as api/server.py"},
                        "node_id": {"type": "string", "description": "Graph node id, as an alternative to path"},
                        "depth": {"type": "integer", "minimum": 1, "maximum": 2, "default": 2},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 75},
                    },
                },
            },
            {
                "name": "graph_explain_change",
                "description": "Explain a likely change surface for a file or node using provenance, symbols, imports, history, and impact clues.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative file path, such as api/server.py"},
                        "node_id": {"type": "string", "description": "Graph node id, as an alternative to path"},
                        "history_limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
                    },
                },
            },
            {
                "name": "graph_infra_context",
                "description": "Return infrastructure-focused context for a file or infrastructure node, including references, tools, and unresolved refs.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative file path, such as infra/main.tf"},
                        "node_id": {"type": "string", "description": "Infrastructure node id, as an alternative to path"},
                    },
                },
            },
        ]

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "graph_search": self.graph_search,
            "graph_node": self.graph_node,
            "graph_neighborhood": self.graph_neighborhood,
            "graph_history": self.graph_history,
            "graph_file_context": self.graph_file_context,
            "graph_impact": self.graph_impact,
            "graph_explain_change": self.graph_explain_change,
            "graph_infra_context": self.graph_infra_context,
        }
        if name not in handlers:
            raise KeyError(f"Unknown tool: {name}")
        data = handlers[name](arguments)
        return {
            "content": [{"type": "text", "text": json.dumps(data, indent=2)}],
            "structuredContent": data,
        }

    def graph_search(self, arguments: dict[str, Any]) -> dict[str, Any]:
        query = str(arguments.get("q", "")).strip().lower()
        limit = max(1, min(int(arguments.get("limit", 10)), 50))
        if not query:
            return {"results": []}
        with self._connection() as conn:
            rows = conn.execute("SELECT id,type,props FROM nodes").fetchall()
        results = []
        terms = [term for term in query.split() if term]
        for row in rows:
            node = self._node_from_row(row)
            haystack = (node["id"] + json.dumps(node["props"])).lower()
            score = sum(term in haystack for term in terms)
            if score:
                props = node["props"]
                results.append({
                    "node_id": node["id"],
                    "type": node["type"],
                    "score": score,
                    "name": props.get("name", props.get("path", node["id"])),
                    "jump_to": {"file": props.get("file", props.get("path", "")), "line": props.get("line", 1)},
                    "provenance": props.get("provenance", {}),
                })
        return {"results": sorted(results, key=lambda item: item["score"], reverse=True)[:limit]}

    def graph_node(self, arguments: dict[str, Any]) -> dict[str, Any]:
        node_id = str(arguments["node_id"])
        with self._connection() as conn:
            row = conn.execute("SELECT id,type,props FROM nodes WHERE id=?", (node_id,)).fetchone()
        if not row:
            raise KeyError(f"Node not found: {node_id}")
        return self._node_from_row(row)

    def graph_neighborhood(self, arguments: dict[str, Any]) -> dict[str, Any]:
        node_id = str(arguments["node_id"])
        depth = max(1, min(int(arguments.get("depth", 1)), 2))
        limit = max(1, min(int(arguments.get("limit", 50)), 200))
        with self._connection() as conn:
            seen = {node_id}
            edge_rows: list[sqlite3.Row] = []
            for _ in range(depth):
                placeholders = ",".join("?" for _ in seen)
                rows = conn.execute(
                    f"SELECT src,dst,label,props FROM edges WHERE src IN ({placeholders}) OR dst IN ({placeholders}) LIMIT ?",
                    [*seen, *seen, limit],
                ).fetchall()
                edge_rows.extend(rows)
                seen.update(value for row in rows for value in (row["src"], row["dst"]))
            edge_rows = list({(row["src"], row["dst"], row["label"]): row for row in edge_rows}.values())[:limit]
            ids = {value for row in edge_rows for value in (row["src"], row["dst"])}
            ids.add(node_id)
            placeholders = ",".join("?" for _ in ids)
            node_rows = conn.execute(f"SELECT id,type,props FROM nodes WHERE id IN ({placeholders})", list(ids)).fetchall()
        return {
            "nodes": [self._node_from_row(row) for row in node_rows],
            "edges": [self._edge_from_row(row) for row in edge_rows],
        }

    def graph_history(self, arguments: dict[str, Any]) -> dict[str, Any]:
        path = str(arguments.get("path", "")).strip()
        limit = max(1, min(int(arguments.get("limit", 10)), 50))
        with self._connection() as conn:
            if path:
                rows = conn.execute(
                    """
                    SELECT n.id,n.type,n.props
                    FROM nodes n
                    JOIN edges e ON e.src = n.id
                    WHERE n.type='history_event' AND e.label='MODIFIED' AND e.dst=?
                    ORDER BY json_extract(n.props, '$.committed_at') DESC
                    LIMIT ?
                    """,
                    (f"file:{path}", limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id,type,props FROM nodes WHERE type='history_event' ORDER BY json_extract(props, '$.committed_at') DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return {"history": [self._node_from_row(row) for row in rows]}

    def graph_file_context(self, arguments: dict[str, Any]) -> dict[str, Any]:
        path = str(arguments["path"])
        history_limit = max(1, min(int(arguments.get("history_limit", 5)), 20))
        file_id = f"file:{path}"
        with self._connection() as conn:
            file_row = conn.execute("SELECT id,type,props FROM nodes WHERE id=?", (file_id,)).fetchone()
            if not file_row:
                raise KeyError(f"File node not found: {file_id}")
            symbol_rows = conn.execute(
                "SELECT n.id,n.type,n.props FROM nodes n JOIN edges e ON e.dst=n.id WHERE e.src=? AND e.label='CONTAINS' ORDER BY json_extract(n.props, '$.line') ASC",
                (file_id,),
            ).fetchall()
            import_rows = conn.execute(
                "SELECT n.id,n.type,n.props FROM nodes n JOIN edges e ON e.dst=n.id WHERE e.src=? AND e.label='IMPORTS' ORDER BY n.id ASC",
                (file_id,),
            ).fetchall()
            config_rows = conn.execute(
                "SELECT n.id,n.type,n.props FROM nodes n JOIN edges e ON e.dst=n.id WHERE e.src=? AND e.label='CONTAINS' AND n.type IN ('config','workflow','container','infrastructure','tool','artifact') ORDER BY n.id ASC",
                (file_id,),
            ).fetchall()
            history_rows = conn.execute(
                """
                SELECT n.id,n.type,n.props
                FROM nodes n
                JOIN edges e ON e.src = n.id
                WHERE n.type='history_event' AND e.label='MODIFIED' AND e.dst=?
                ORDER BY json_extract(n.props, '$.committed_at') DESC
                LIMIT ?
                """,
                (file_id, history_limit),
            ).fetchall()
        return {
            "file": self._node_from_row(file_row),
            "symbols": [self._node_from_row(row) for row in symbol_rows],
            "imports": [self._node_from_row(row) for row in import_rows],
            "configs": [self._node_from_row(row) for row in config_rows],
            "history": [self._node_from_row(row) for row in history_rows],
        }

    def graph_impact(self, arguments: dict[str, Any]) -> dict[str, Any]:
        node_id = self._normalize_target(arguments)
        depth = max(1, min(int(arguments.get("depth", 2)), 2))
        limit = max(1, min(int(arguments.get("limit", 75)), 200))
        neighborhood = self.graph_neighborhood({"node_id": node_id, "depth": depth, "limit": limit})
        focal = next((node for node in neighborhood["nodes"] if node["id"] == node_id), None)
        if not focal:
            raise KeyError(f"Node not found: {node_id}")

        connected_ids = set()
        incoming = []
        outgoing = []
        for edge in neighborhood["edges"]:
            if edge["src"] == node_id:
                outgoing.append(edge)
                connected_ids.add(edge["dst"])
            elif edge["dst"] == node_id:
                incoming.append(edge)
                connected_ids.add(edge["src"])

        nodes_by_id = {node["id"]: node for node in neighborhood["nodes"]}
        direct_nodes = [nodes_by_id[item] for item in connected_ids if item in nodes_by_id]
        direct_nodes.sort(key=self._display_name)
        related_files = [node for node in direct_nodes if node["type"] == "file"]
        related_symbols = [node for node in direct_nodes if node["type"] == "symbol"]
        callers = [nodes_by_id[edge["src"]] for edge in incoming if edge["label"] == "CALLS" and edge["src"] in nodes_by_id]
        callees = [nodes_by_id[edge["dst"]] for edge in outgoing if edge["label"] == "CALLS" and edge["dst"] in nodes_by_id]

        return {
            "target": focal,
            "edge_summary": {
                "incoming": self._edge_summary(incoming),
                "outgoing": self._edge_summary(outgoing),
                "neighborhood": self._edge_summary(neighborhood["edges"]),
            },
            "related_files": related_files[:20],
            "related_symbols": related_symbols[:20],
            "callers": callers[:20],
            "callees": callees[:20],
            "neighborhood_size": {
                "nodes": len(neighborhood["nodes"]),
                "edges": len(neighborhood["edges"]),
            },
        }

    def graph_explain_change(self, arguments: dict[str, Any]) -> dict[str, Any]:
        node_id = self._normalize_target(arguments)
        history_limit = max(1, min(int(arguments.get("history_limit", 5)), 10))
        impact = self.graph_impact({"node_id": node_id, "depth": 2, "limit": 100})
        target = impact["target"]
        props = target["props"]
        path = props.get("path") or props.get("file")
        history: list[dict[str, Any]] = []

        if path:
            history = self.graph_history({"path": path, "limit": history_limit})["history"]

        reasons: list[str] = []
        if impact["related_symbols"]:
            reasons.append(f"Contains or connects to {len(impact['related_symbols'])} nearby symbols")
        if impact["callers"]:
            reasons.append(f"Has {len(impact['callers'])} caller relationships")
        if impact["callees"]:
            reasons.append(f"Touches {len(impact['callees'])} callee relationships")
        if impact["related_files"]:
            reasons.append(f"Touches {len(impact['related_files'])} directly connected files")
        if history:
            reasons.append(f"Has {len(history)} historical commit records in the graph")
        if not reasons:
            reasons.append("Only local structural context is available right now")

        return {
            "target": target,
            "summary": {
                "name": self._display_name(target),
                "type": target["type"],
                "path": path,
                "provenance": props.get("provenance", {}),
                "change_surface": reasons,
            },
            "history": history,
            "impact": {
                "edge_summary": impact["edge_summary"],
                "callers": impact["callers"],
                "callees": impact["callees"],
                "related_files": impact["related_files"],
                "related_symbols": impact["related_symbols"],
            },
        }

    def graph_infra_context(self, arguments: dict[str, Any]) -> dict[str, Any]:
        path = str(arguments.get("path", "")).strip()
        node_id = str(arguments.get("node_id", "")).strip()
        if not path and not node_id:
            raise KeyError("Expected either 'path' or 'node_id'")

        with self._connection() as conn:
            infra_rows: list[sqlite3.Row]
            file_node: dict[str, Any] | None = None

            if path:
                file_id = f"file:{path}"
                file_row = conn.execute("SELECT id,type,props FROM nodes WHERE id=?", (file_id,)).fetchone()
                if not file_row:
                    raise KeyError(f"File node not found: {file_id}")
                file_node = self._node_from_row(file_row)
                infra_rows = conn.execute(
                    "SELECT n.id,n.type,n.props FROM nodes n JOIN edges e ON e.dst=n.id WHERE e.src=? AND e.label='CONTAINS' AND n.type IN ('infrastructure','workflow','container') ORDER BY json_extract(n.props, '$.line') ASC",
                    (file_id,),
                ).fetchall()
            else:
                row = conn.execute("SELECT id,type,props FROM nodes WHERE id=?", (node_id,)).fetchone()
                if not row:
                    raise KeyError(f"Node not found: {node_id}")
                node = self._node_from_row(row)
                if node["type"] not in {"infrastructure", "workflow", "container"}:
                    raise KeyError(f"Node is not infrastructure-like: {node_id}")
                infra_rows = [row]
                file_path = node["props"].get("file")
                if file_path:
                    file_row = conn.execute("SELECT id,type,props FROM nodes WHERE id=?", (f"file:{file_path}",)).fetchone()
                    if file_row:
                        file_node = self._node_from_row(file_row)

            items: list[dict[str, Any]] = []
            for infra_row in infra_rows:
                infra = self._node_from_row(infra_row)
                refs = conn.execute(
                    "SELECT src,dst,label,props FROM edges WHERE src=? AND label IN ('REFERENCES','USES','USES_CONFIGMAP','USES_SECRET','USES_PVC','USES_TF_MODULE','USES_TF_DATA','USES_TF_RESOURCE','USES_TF_PROVIDER','DEPENDS_ON_TF_MODULE','DEPENDS_ON_TF_DATA','DEPENDS_ON_TF_RESOURCE','DEPENDS_ON_TF_PROVIDER') ORDER BY label,dst",
                    (infra["id"],),
                ).fetchall()
                linked = [self._edge_from_row(ref) for ref in refs]
                linked_targets: list[dict[str, Any]] = []
                for edge in linked:
                    target_row = conn.execute("SELECT id,type,props FROM nodes WHERE id=?", (edge["dst"],)).fetchone()
                    if target_row:
                        linked_targets.append(self._node_from_row(target_row))

                unresolved = []
                linked_target_ids = {edge["dst"] for edge in linked}
                for ref in infra["props"].get("refs", []):
                    target = str(ref.get("target", ""))
                    kind = str(ref.get("kind", "artifact"))
                    candidate_id = f"tool:{target}" if kind == "tool" else None
                    if candidate_id and candidate_id in linked_target_ids:
                        continue
                    unresolved.append(ref)

                items.append(
                    {
                        "node": infra,
                        "linked_edges": linked,
                        "linked_targets": linked_targets,
                        "unresolved_refs": unresolved,
                    }
                )

        return {
            "file": file_node,
            "infrastructure": items,
            "counts": {
                "infrastructure_nodes": len(items),
                "linked_edges": sum(len(item["linked_edges"]) for item in items),
                "unresolved_refs": sum(len(item["unresolved_refs"]) for item in items),
            },
        }


def main() -> int:
    server = GraphMCPServer(DEFAULT_DB)
    while True:
        try:
            message = _read_message()
        except Exception as exc:
            _write_message(_error(-32700, f"Parse error: {exc}"))
            continue
        if message is None:
            return 0
        request_id = message.get("id")
        method = message.get("method")
        params = message.get("params", {})

        try:
            if method == "initialize":
                _write_message(_result(server.initialize(), request_id))
            elif method == "notifications/initialized":
                continue
            elif method == "tools/list":
                _write_message(_result({"tools": server.tools()}, request_id))
            elif method == "tools/call":
                _write_message(_result(server.call_tool(str(params.get("name", "")), params.get("arguments", {})), request_id))
            else:
                _write_message(_error(-32601, f"Method not found: {method}", request_id))
        except FileNotFoundError as exc:
            _write_message(_error(-32001, str(exc), request_id))
        except KeyError as exc:
            _write_message(_error(-32002, str(exc), request_id))
        except Exception as exc:
            _write_message(_error(-32000, f"Server error: {exc}", request_id))


if __name__ == "__main__":
    raise SystemExit(main())