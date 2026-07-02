"""LangGraph "both-route" subgraph: BIM graph facts + code RAG -> deterministic verdict.

    extract_element -> {fetch_facts, fetch_clause} (parallel) -> evaluate -> format -> END

fetch_facts hits the BIM knowledge graph (LadybugDB) with a FIXED parametric
Cypher query (never free-form text-to-Cypher — this is the safety-critical
numeric path). fetch_clause hits the tree-index RAG over CSA A23.3-14 to
surface the governing clause for citation. evaluate computes the PASS/FAIL
verdict in pure Python (aecdemos.compliance.checks) — no LLM ever touches the
numbers.
"""
from __future__ import annotations

import logging
import re
from typing import List, Optional, TypedDict

from langgraph.graph import END, StateGraph

from ..config import get_llm, have_llm
from ..graphdb.ladybug_client import get_ladybug_manager
from .checks import check_min_longitudinal_reinforcement, gross_area_mm2, total_steel_area_mm2

log = logging.getLogger("COMPLIANCE_SUBGRAPH")

_TAG_RE = re.compile(r"[Cc]\d{2,}")

_CLAUSE_QUERY = "minimum area of longitudinal reinforcement for a column"

_EXTRACT_PROMPT = (
    "Extract the single column tag or name the user is asking about. "
    "Reply with ONLY the identifier, nothing else.\n\nQuestion: {question}"
)

_FACTS_QUERY = """
MATCH (c:`Column`)-[:REINFORCED_BY]->(r:Rebar)
WHERE c.tag = $tag OR c.name CONTAINS $tag
RETURN c.name AS name, c.tag AS tag, c.width_mm AS width_mm, c.depth_mm AS depth_mm,
       collect(r.nominal_diameter_mm) AS diameters
"""

_MATERIAL_QUERY = """
MATCH (c:`Column`)-[:MADE_OF]->(m:Material) WHERE c.tag=$tag OR c.name CONTAINS $tag
RETURN m.compressive_strength_mpa AS fc LIMIT 1
"""


class ComplianceState(TypedDict, total=False):
    query: str
    element_tag: str
    element: dict
    clause_passages: List[dict]
    check: dict
    answer: str
    error: str


def build_compliance_subgraph(llm=None):
    def extract_element(state: ComplianceState) -> ComplianceState:
        query = state.get("query", "")
        m = _TAG_RE.search(query)
        if m:
            return {"element_tag": m.group(0)}

        if not have_llm():
            return {"error": f"Could not identify a column in the question: {query!r}"}
        try:
            model = llm or get_llm(fast=True)
            resp = model.invoke(_EXTRACT_PROMPT.format(question=query))
            tag = getattr(resp, "content", str(resp)).strip()
        except Exception as exc:
            log.warning("extract_element LLM call failed: %s", exc)
            tag = ""

        if not tag:
            return {"error": f"Could not identify a column in the question: {query!r}"}
        return {"element_tag": tag}

    def fetch_facts(state: ComplianceState) -> ComplianceState:
        tag = state.get("element_tag")
        if not tag:
            return {}

        mgr = get_ladybug_manager()
        res = mgr.execute(_FACTS_QUERY, {"tag": tag})
        if not res.get("success") or not res.get("rows"):
            return {"error": f"Column '{tag}' not found in the BIM graph."}

        columns = res["columns"]
        row = res["rows"][0]
        by_col = dict(zip(columns, row))

        fc = None
        try:
            mat_res = mgr.execute(_MATERIAL_QUERY, {"tag": tag})
            if mat_res.get("success") and mat_res.get("rows"):
                mat_cols = mat_res["columns"]
                fc = dict(zip(mat_cols, mat_res["rows"][0])).get("fc")
        except Exception:
            log.warning("Material lookup failed for tag=%s", tag, exc_info=True)

        element = {
            "name": by_col.get("name"),
            "tag": by_col.get("tag"),
            "width_mm": by_col.get("width_mm"),
            "depth_mm": by_col.get("depth_mm"),
            "diameters": [float(d) for d in (by_col.get("diameters") or [])],
            "fc": fc,
        }
        return {"element": element}

    def fetch_clause(state: ComplianceState) -> ComplianceState:
        try:
            from ..rag.tree_retriever import retrieve

            passages = retrieve(_CLAUSE_QUERY, strategy="beam")
        except Exception as exc:
            log.warning("fetch_clause failed, continuing without a citation: %s", exc)
            passages = []
        return {"clause_passages": passages}

    def evaluate(state: ComplianceState) -> ComplianceState:
        if state.get("error"):
            return {}
        element = state.get("element")
        if not element:
            return {}
        a_g = gross_area_mm2(element.get("width_mm") or 0.0, element.get("depth_mm") or 0.0)
        a_st = total_steel_area_mm2(element.get("diameters") or [])
        check = check_min_longitudinal_reinforcement(a_st, a_g)
        return {"check": check}

    def format_answer(state: ComplianceState) -> ComplianceState:
        if state.get("error"):
            return {"answer": state["error"]}

        element = state.get("element") or {}
        check = state.get("check") or {}
        if not element or not check:
            return {"answer": "Could not evaluate compliance: missing element data."}

        passages = state.get("clause_passages") or []
        cite = passages[0]["cite"] if passages else "CSA A23.3-14 §10.9.1"

        verdict = "PASS" if check.get("passes") else "FAIL"
        diameters = element.get("diameters") or []
        n_bars = len(diameters)
        bar_dia = diameters[0] if diameters else 0.0

        answer = (
            f"{element.get('name')} (tag {element.get('tag')}): "
            f"section {element.get('width_mm')} x {element.get('depth_mm')} mm, "
            f"A_g={check.get('gross_area_mm2')} mm^2, "
            f"{n_bars} bars @ {bar_dia} mm, A_st={check.get('steel_area_mm2')} mm^2, "
            f"rho={check.get('ratio_pct')}% -> {verdict} "
            f"(required min area {check.get('required_min_area_mm2')} mm^2, "
            f"allowed max area {check.get('allowed_max_area_mm2')} mm^2). "
            f"{check.get('reason')}. Citation: {cite}"
        )
        return {"answer": answer}

    g = StateGraph(ComplianceState)
    g.add_node("extract_element", extract_element)
    g.add_node("fetch_facts", fetch_facts)
    g.add_node("fetch_clause", fetch_clause)
    g.add_node("evaluate", evaluate)
    g.add_node("format", format_answer)
    g.set_entry_point("extract_element")
    g.add_edge("extract_element", "fetch_facts")
    g.add_edge("extract_element", "fetch_clause")
    g.add_edge("fetch_facts", "evaluate")
    g.add_edge("fetch_clause", "evaluate")
    g.add_edge("evaluate", "format")
    g.add_edge("format", END)
    return g.compile()
