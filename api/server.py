from __future__ import annotations
import json
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from .nl_mapper import terms

app = FastAPI(title="Local Code Graph", version="0.1.0")
DEFAULT_DB = os.environ.get("GRAPH_DB", "db/graph.sqlite")

class IndexRequest(BaseModel):
    root: str
    out: str = DEFAULT_DB

class NLQuery(BaseModel):
    q: str


def _search_result(node: dict[str, Any], score: int, snippet: str) -> dict[str, Any]:
    props = node["props"]
    return {
        "node_id": node["id"],
        "score": score,
        "snippet": snippet,
        "jump_to": {"file": props.get("file", props.get("path", "")), "line": props.get("line", 1)},
        "provenance": props.get("provenance", {}),
    }

def connection() -> sqlite3.Connection:
    if not Path(DEFAULT_DB).exists():
        raise HTTPException(404, f"Graph database not found: {DEFAULT_DB}. Run the indexer first.")
    conn = sqlite3.connect(DEFAULT_DB)
    conn.row_factory = sqlite3.Row
    return conn

def as_node(row: sqlite3.Row) -> dict[str, Any]:
    return {"id": row["id"], "type": row["type"], "props": json.loads(row["props"])}

@app.get("/", include_in_schema=False)
def graph_explorer() -> FileResponse:
    return FileResponse(Path(__file__).parent / "static" / "index.html")

@app.post("/index")
def index(request: IndexRequest) -> dict[str, str]:
    if not Path(request.root).is_dir():
        raise HTTPException(400, "root must be an existing directory")
    job_id = str(uuid.uuid4())
    subprocess.Popen([sys.executable, "-m", "indexer.main", "--root", request.root, "--out", request.out], cwd=str(Path(__file__).parent.parent))
    return {"status": "started", "job_id": job_id}

@app.get("/node/{node_id:path}")
def node(node_id: str) -> dict[str, Any]:
    with connection() as conn:
        row = conn.execute("SELECT id,type,props FROM nodes WHERE id=?", (node_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Node not found")
    return as_node(row)

@app.get("/edges")
def edges(src: str | None = None, dst: str | None = None, label: str | None = None) -> list[dict[str, Any]]:
    clauses, values = [], []
    for field, value in (("src", src), ("dst", dst), ("label", label)):
        if value is not None:
            clauses.append(f"{field}=?")
            values.append(value)
    statement = "SELECT src,dst,label,props FROM edges" + (" WHERE " + " AND ".join(clauses) if clauses else "")
    with connection() as conn:
        rows = conn.execute(statement, values).fetchall()
    return [{"src": r["src"], "dst": r["dst"], "label": r["label"], "props": json.loads(r["props"])} for r in rows]

@app.get("/graph")
def graph(node_id: str | None = None, depth: int = Query(1, ge=1, le=2), limit: int = Query(150, ge=1, le=500)) -> dict[str, list[dict[str, Any]]]:
    """Return a bounded graph, or a selected node's connected neighborhood."""
    with connection() as conn:
        if not node_id:
            edge_rows = conn.execute("SELECT src,dst,label,props FROM edges LIMIT ?", (limit,)).fetchall()
        else:
            seen = {node_id}
            edge_rows = []
            for _ in range(depth):
                placeholders = ",".join("?" for _ in seen)
                rows = conn.execute(f"SELECT src,dst,label,props FROM edges WHERE src IN ({placeholders}) OR dst IN ({placeholders}) LIMIT ?", [*seen, *seen, limit]).fetchall()
                edge_rows.extend(rows)
                seen.update(value for row in rows for value in (row["src"], row["dst"]))
            edge_rows = list({(row["src"], row["dst"], row["label"]): row for row in edge_rows}.values())[:limit]
        ids = {value for row in edge_rows for value in (row["src"], row["dst"])}
        if node_id:
            ids.add(node_id)
        if not ids:
            return {"nodes": [], "edges": []}
        placeholders = ",".join("?" for _ in ids)
        node_rows = conn.execute(f"SELECT id,type,props FROM nodes WHERE id IN ({placeholders})", list(ids)).fetchall()
    return {"nodes": [as_node(row) for row in node_rows], "edges": [{"src": row["src"], "dst": row["dst"], "label": row["label"], "props": json.loads(row["props"])} for row in edge_rows]}

@app.post("/query/nl")
def nl_query(query: NLQuery, limit: int = Query(20, ge=1, le=100)) -> dict[str, list[dict[str, Any]]]:
    words = terms(query.q)
    with connection() as conn:
        rows = conn.execute("SELECT id,type,props FROM nodes WHERE type IN ('symbol','file','history_event','author','module','config','workflow','container','infrastructure','tool','artifact')").fetchall()
        nodes = [as_node(row) for row in rows]
        nodes_by_id = {node["id"]: node for node in nodes}

        # Rule-based graph intent: callers/callees around a named symbol.
        query_lower = query.q.lower()
        if any(token in query_lower for token in ("call", "calls", "caller", "called")):
            targets = [
                node
                for node in nodes
                if node["type"] == "symbol"
                and (
                    any(word in node["props"].get("name", "").lower() for word in words)
                    or any(word in node["id"].lower() for word in words)
                )
            ]

            if targets:
                results: list[dict[str, Any]] = []
                seen_result_ids: set[str] = set()
                for target in targets:
                    target_name = target["props"].get("name", target["id"])

                    inbound = conn.execute("SELECT src FROM edges WHERE dst=? AND label='CALLS'", (target["id"],)).fetchall()
                    for edge in inbound:
                        caller = nodes_by_id.get(edge["src"])
                        if caller and caller["id"] not in seen_result_ids:
                            results.append(_search_result(caller, 12, f"Calls {target_name}"))
                            seen_result_ids.add(caller["id"])

                    outbound = conn.execute("SELECT dst FROM edges WHERE src=? AND label='CALLS'", (target["id"],)).fetchall()
                    for edge in outbound:
                        callee = nodes_by_id.get(edge["dst"])
                        if callee and callee["id"] not in seen_result_ids:
                            results.append(_search_result(callee, 11, f"Called by {target_name}"))
                            seen_result_ids.add(callee["id"])

                    # If no linked call edges exist yet, still return the matched symbol as a useful anchor.
                    if target["id"] not in seen_result_ids:
                        results.append(_search_result(target, 9, f"Matched symbol {target_name}"))
                        seen_result_ids.add(target["id"])

                if results:
                    return {"results": results[:limit]}

    results: list[dict[str, Any]] = []
    for item in nodes:
        score = sum(word in (item["id"] + json.dumps(item["props"])).lower() for word in words)
        if score:
            snippet = item["props"].get("ast_preview", item["props"].get("name", ""))
            results.append(_search_result(item, score, snippet))
    return {"results": sorted(results, key=lambda result: result["score"], reverse=True)[:limit]}
