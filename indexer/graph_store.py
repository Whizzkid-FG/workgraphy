from __future__ import annotations

import json
import sqlite3
from pathlib import Path

class GraphStore:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS nodes (id TEXT PRIMARY KEY, type TEXT NOT NULL, props TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS edges (src TEXT NOT NULL, dst TEXT NOT NULL, label TEXT NOT NULL, props TEXT NOT NULL,
            UNIQUE(src, dst, label));
        CREATE TABLE IF NOT EXISTS artifact_index (
            path TEXT PRIMARY KEY,
            fingerprint TEXT NOT NULL,
            indexed_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(type);
        CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src);
        CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst);
        CREATE INDEX IF NOT EXISTS idx_edges_label ON edges(label);
        """)

    def clear(self) -> None:
        self.conn.execute("DELETE FROM edges")
        self.conn.execute("DELETE FROM nodes")
        self.conn.execute("DELETE FROM artifact_index")

    def artifact_fingerprints(self) -> dict[str, str]:
        rows = self.conn.execute("SELECT path,fingerprint FROM artifact_index").fetchall()
        return {row[0]: row[1] for row in rows}

    def upsert_artifact(self, path: str, fingerprint: str, indexed_at: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO artifact_index(path,fingerprint,indexed_at) VALUES(?,?,?)",
            (path, fingerprint, indexed_at),
        )

    def remove_artifact(self, path: str) -> None:
        file_id = f"file:{path}"
        prefix = f"{path}:%"
        config_prefixes = [f"config:{path}:%", f"workflow:{path}:%", f"container:{path}:%", f"infrastructure:{path}:%"]
        symbol_rows = self.conn.execute("SELECT id FROM nodes WHERE id LIKE ?", (prefix,)).fetchall()
        symbol_ids = [row[0] for row in symbol_rows]

        config_ids: list[str] = []
        for config_prefix in config_prefixes:
            rows = self.conn.execute("SELECT id FROM nodes WHERE id LIKE ?", (config_prefix,)).fetchall()
            config_ids.extend(row[0] for row in rows)

        self.conn.execute("DELETE FROM edges WHERE src=? OR dst=?", (file_id, file_id))
        self.conn.execute("DELETE FROM nodes WHERE id=?", (file_id,))

        for symbol_id in symbol_ids:
            self.conn.execute("DELETE FROM edges WHERE src=? OR dst=?", (symbol_id, symbol_id))
        if symbol_ids:
            placeholders = ",".join("?" for _ in symbol_ids)
            self.conn.execute(f"DELETE FROM nodes WHERE id IN ({placeholders})", symbol_ids)

        if config_ids:
            placeholders = ",".join("?" for _ in config_ids)
            self.conn.execute(f"DELETE FROM edges WHERE src IN ({placeholders}) OR dst IN ({placeholders})", config_ids)
            self.conn.execute(f"DELETE FROM nodes WHERE id IN ({placeholders})", config_ids)

        self.conn.execute("DELETE FROM artifact_index WHERE path=?", (path,))

    def clear_edges_by_label(self, label: str) -> None:
        self.conn.execute("DELETE FROM edges WHERE label=?", (label,))

    def symbols(self) -> list[dict]:
        rows = self.conn.execute("SELECT id,props FROM nodes WHERE type='symbol'").fetchall()
        symbols = []
        for row in rows:
            symbols.append({"id": row[0], "props": json.loads(row[1])})
        return symbols

    def add_node(self, node_id: str, kind: str, props: dict) -> None:
        self.conn.execute("INSERT OR REPLACE INTO nodes(id,type,props) VALUES(?,?,?)", (node_id, kind, json.dumps(props)))

    def add_edge(self, src: str, dst: str, label: str, props: dict | None = None) -> None:
        self.conn.execute("INSERT OR REPLACE INTO edges(src,dst,label,props) VALUES(?,?,?,?)", (src, dst, label, json.dumps(props or {})))

    def commit(self) -> None:
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
