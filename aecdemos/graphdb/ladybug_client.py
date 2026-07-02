"""Thread-safe singleton wrapper around an embedded LadybugDB.

LadybugDB is the maintained successor to Kùzu (Kuzu was archived in Oct 2025);
it's a MIT-licensed fork with the same property-graph model and Cypher dialect,
so this client is a drop-in for the original Sidian `KuzuManager`.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from threading import Lock
from typing import Any, Dict, Optional

import ladybug as lb

from ..config import LADYBUG_DB_PATH

logger = logging.getLogger("LADYBUG_DB")

SCHEMA_PATH = Path(__file__).with_name("schema.cypher")


class LadybugManager:
    _instance: Optional["LadybugManager"] = None
    _lock = Lock()

    def __new__(cls, *a, **k):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self, db_path: Optional[str] = None):
        if getattr(self, "_initialized", False):
            return
        with self._lock:
            if self._initialized:
                return
            db_path = db_path or LADYBUG_DB_PATH
            os.makedirs(os.path.dirname(db_path), exist_ok=True)
            logger.info("Opening Ladybug database at %s", db_path)
            self.db = lb.Database(db_path)
            self.conn = lb.Connection(self.db)
            self._initialized = True

    # -- schema ------------------------------------------------------------
    def is_empty(self) -> bool:
        try:
            res = self.conn.execute("CALL show_tables() RETURN *")
            return not res.has_next()
        except Exception:
            return True

    def load_schema(self) -> None:
        """Execute the DDL in schema.cypher (idempotent per statement)."""
        text = SCHEMA_PATH.read_text(encoding="utf-8")
        for stmt in _split_statements(text):
            try:
                self.conn.execute(stmt)
            except Exception as exc:  # table may already exist
                if "already exists" not in str(exc).lower():
                    logger.warning("schema stmt failed: %s -> %s", stmt[:60], exc)

    # -- execution ---------------------------------------------------------
    def execute(self, query: str, params: Optional[dict] = None) -> Dict[str, Any]:
        try:
            result = self.conn.execute(query, params or {})
            # A DDL/DML statement may return no result set.
            if not hasattr(result, "get_column_names"):
                return {"success": True, "columns": [], "rows": [], "row_count": 0}
            columns = result.get_column_names()
            rows = []
            while result.has_next():
                rows.append(result.get_next())
            return {
                "success": True,
                "columns": columns,
                "rows": rows,
                "row_count": len(rows),
            }
        except Exception as exc:
            logger.error("Cypher execution failed: %s", exc)
            return {"success": False, "error": str(exc), "query": query}

    def get_schema(self) -> Dict[str, Any]:
        try:
            res = self.conn.execute("CALL show_tables() RETURN *")
            tables = []
            while res.has_next():
                tables.append(res.get_next())
            return {"success": True, "tables": tables}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def counts(self) -> Dict[str, int]:
        """Row count per node table — handy for demo summaries."""
        from ..guardrail import VALID_NODE_LABELS

        out: Dict[str, int] = {}
        for label in sorted(VALID_NODE_LABELS):
            tbl = f"`{label}`" if label == "Column" else label
            r = self.execute(f"MATCH (n:{tbl}) RETURN count(n) AS c")
            if r.get("success") and r["rows"]:
                out[label] = r["rows"][0][0]
        return out


def _split_statements(text: str):
    """Split a Cypher file into individual statements, stripping // comments."""
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("//"):
            continue
        lines.append(line)
    body = "\n".join(lines)
    for stmt in body.split(";"):
        stmt = stmt.strip()
        if stmt:
            yield stmt


def get_ladybug_manager() -> LadybugManager:
    return LadybugManager()
