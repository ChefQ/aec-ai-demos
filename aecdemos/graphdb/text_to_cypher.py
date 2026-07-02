"""Text-to-Cypher assistant: generate -> verify (guardrail) -> execute -> format.

Standalone port of the Sidian `TextToCypherAssistant`. The guardrail is the
same 5-check verifier used everywhere else in this repo.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional

from ..config import get_llm
from ..guardrail import CypherVerifier
from .ladybug_client import LadybugManager, get_ladybug_manager
from .prompts import build_system_prompt

log = logging.getLogger("TEXT_TO_CYPHER")


class TextToCypherAssistant:
    def __init__(self, mgr: Optional[LadybugManager] = None, llm=None, verifier=None):
        self.mgr = mgr or get_ladybug_manager()
        self._llm = llm  # lazy: only needed for generation
        self.verifier = verifier or CypherVerifier()
        self.system_prompt = build_system_prompt()

    @property
    def llm(self):
        if self._llm is None:
            self._llm = get_llm(fast=True)
        return self._llm

    # -- step 1: generate --------------------------------------------------
    def generate_cypher(self, user_query: str) -> Dict[str, Any]:
        messages = [
            ("system", self.system_prompt),
            ("human", f"Question: {user_query}"),
        ]
        resp = self.llm.invoke(messages)
        content = getattr(resp, "content", str(resp)).strip()
        # strip code fences
        if content.startswith("```"):
            content = content.split("```")[1]
            content = content[4:].strip() if content.lower().startswith("json") else content.strip()
        try:
            data = json.loads(content)
            return {
                "cypher": data.get("cypher_query"),
                "reasoning": data.get("reasoning", ""),
                "confidence": float(data.get("confidence", 0.0)),
            }
        except json.JSONDecodeError:
            # last-ditch: pull a MATCH...RETURN block out of prose
            import re
            m = re.search(r"(MATCH[\s\S]+?RETURN[\s\S]+)", content, re.IGNORECASE)
            return {"cypher": m.group(1).strip() if m else None,
                    "reasoning": "extracted from prose", "confidence": 0.4}

    # -- step 3: execute + format -----------------------------------------
    def execute_and_format(self, cypher: str) -> Dict[str, Any]:
        res = self.mgr.execute(cypher)
        if not res.get("success"):
            return {"success": False, "error": res.get("error"), "documents": [], "row_count": 0}
        docs = self._as_documents(res, cypher)
        return {"success": True, "documents": docs, "row_count": res["row_count"],
                "columns": res["columns"], "rows": res["rows"]}

    def _as_documents(self, res: Dict, cypher: str) -> List[Dict]:
        cols, rows = res["columns"], res["rows"]
        if not rows:
            return [{"content": "No results found for the graph query.",
                     "metadata": {"source": "bim_graph", "cypher": cypher, "row_count": 0}}]
        docs = []
        for i, row in enumerate(rows[:20]):
            body = "\n".join(f"{c}: {v}" for c, v in zip(cols, row))
            docs.append({"content": body,
                         "metadata": {"source": "bim_graph", "cypher": cypher, "row_index": i}})
        if len(rows) > 20:
            docs.append({"content": f"... and {len(rows) - 20} more rows",
                         "metadata": {"source": "bim_graph", "cypher": cypher}})
        return docs

    # -- orchestration -----------------------------------------------------
    def query(self, user_query: str) -> Dict[str, Any]:
        t0 = time.time()
        gen = self.generate_cypher(user_query)
        cypher = gen.get("cypher")
        if not cypher:
            return _fail("Could not generate a Cypher query", gen, t0)

        verdict = self.verifier.verify(cypher)
        if not verdict.approved and verdict.corrected_query:
            cypher = verdict.corrected_query
            verdict = self.verifier.verify(cypher)
        if not verdict.approved:
            return {
                "success": False, "cypher_query": cypher,
                "verification": verdict.to_dict(),
                "error": "Query blocked by guardrail: " + "; ".join(verdict.issues),
                "documents": [], "row_count": 0, "latency_ms": (time.time() - t0) * 1000,
                **_gen_fields(gen),
            }

        ex = self.execute_and_format(cypher)
        out = {
            "success": ex["success"], "cypher_query": cypher,
            "verification": verdict.to_dict(),
            "documents": ex.get("documents", []), "row_count": ex.get("row_count", 0),
            "columns": ex.get("columns", []), "rows": ex.get("rows", []),
            "error": ex.get("error"), "latency_ms": (time.time() - t0) * 1000,
            **_gen_fields(gen),
        }
        return out


def _gen_fields(gen: Dict) -> Dict:
    return {"reasoning": gen.get("reasoning", ""), "confidence": gen.get("confidence", 0.0)}


def _fail(msg: str, gen: Dict, t0: float) -> Dict:
    return {"success": False, "cypher_query": None, "verification": None,
            "error": msg, "documents": [], "row_count": 0,
            "latency_ms": (time.time() - t0) * 1000, **_gen_fields(gen)}


def query_graph(user_query: str) -> Dict[str, Any]:
    return TextToCypherAssistant().query(user_query)
