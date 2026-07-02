"""Router graph: classify -> fan out to BIM-graph and/or RAG -> synthesize.

Mirrors the Sidian architecture (Orchestrator -> DB-Retrieval / RAG -> Synthesizer)
in miniature. One invocation = one LangSmith trace containing the router, the
chosen subgraph(s), and the final synthesis.
"""
from __future__ import annotations

import re
from typing import List, Optional, TypedDict

from langgraph.graph import END, StateGraph

from ..config import get_llm, have_llm
from ..graphdb.subgraph import build_graph_subgraph
from ..rag.subgraph import build_rag_subgraph

ROUTE_PROMPT = """Classify the user's question to pick the best data source.

- "graph": questions about a specific building model's elements — counts, levels,
  properties, materials of walls/beams/columns/floors/doors/windows.
- "rag": questions about engineering knowledge, codes, design methods, or concepts
  found in technical documents.
- "both": needs the building model AND reference knowledge.
- "compliance": asks whether a specific building element satisfies/meets/complies with
  a code requirement (e.g. minimum reinforcement) — needs the model AND the code, then
  a numeric check.

Question: {question}

Respond with ONLY one word: graph, rag, both, or compliance.
"""

_COMPLIANCE_KW = [
    "comply", "compliant", "complies", "satisfy", "satisfies", "meet ", "meets",
    "minimum reinforcement", "code check", "conform",
]
_ELEMENT_TAG_RE = re.compile(r"[Cc]\d{2,}")


class RouterState(TypedDict, total=False):
    query: str
    route: str
    branches: List[str]
    graph_docs: List[dict]
    graph_cypher: Optional[str]
    graph_rows: List[list]
    graph_columns: List[str]
    verification: Optional[dict]
    rag_answer: str
    rag_passages: List[dict]
    element: Optional[dict]
    check: Optional[dict]
    answer: str


def _heuristic_route(q: str) -> str:
    ql = q.lower()
    has_element = bool(_ELEMENT_TAG_RE.search(q)) or "column" in ql or "beam" in ql
    if has_element and any(k in ql for k in _COMPLIANCE_KW):
        return "compliance"

    graph_kw = ["how many", "count", "level", "beam", "column", "wall", "floor",
                "door", "window", "structural", "material", "project", "model"]
    rag_kw = ["how do", "what is", "why", "code", "standard", "design", "method",
              "requirement", "load", "lrfd", "eurocode", "factor", "explain"]
    g = sum(k in ql for k in graph_kw)
    r = sum(k in ql for k in rag_kw)
    if g and r:
        return "both"
    return "graph" if g >= r else "rag"


def build_router(graph_sub=None, rag_sub=None, llm=None):
    graph_sub = graph_sub or build_graph_subgraph()
    rag_sub = rag_sub or build_rag_subgraph()

    def route(state: RouterState) -> RouterState:
        q = state["query"]
        choice = None
        if have_llm():
            try:
                model = llm or get_llm(fast=True)
                resp = model.invoke(ROUTE_PROMPT.format(question=q))
                text = getattr(resp, "content", str(resp)).strip().lower()
                for c in ("compliance", "both", "graph", "rag"):
                    if c in text:
                        choice = c
                        break
            except Exception:
                choice = None
        choice = choice or _heuristic_route(q)
        branches = ["compliance_branch"] if choice == "compliance" else \
                   ["graph_branch", "rag_branch"] if choice == "both" else \
                   ["graph_branch"] if choice == "graph" else ["rag_branch"]
        return {"route": choice, "branches": branches}

    def graph_branch(state: RouterState) -> RouterState:
        res = graph_sub.invoke({"query": state["query"]})
        return {"graph_docs": res.get("documents", []),
                "graph_cypher": res.get("cypher_query"),
                "graph_rows": res.get("rows", []),
                "graph_columns": res.get("columns", []),
                "verification": res.get("verification")}

    def rag_branch(state: RouterState) -> RouterState:
        res = rag_sub.invoke({"query": state["query"]})
        return {"rag_answer": res.get("answer", ""),
                "rag_passages": res.get("passages", [])}

    def compliance_branch(state: RouterState) -> RouterState:
        from ..compliance.subgraph import build_compliance_subgraph

        res = build_compliance_subgraph().invoke({"query": state["query"]})
        return {"answer": res.get("answer", ""), "route": "compliance",
                "element": res.get("element"), "check": res.get("check")}

    def synthesize(state: RouterState) -> RouterState:
        if state.get("route") == "compliance" and state.get("answer"):
            return {"answer": state["answer"]}

        parts = []
        if state.get("graph_docs"):
            rows = "\n".join(d["content"] for d in state["graph_docs"][:10])
            parts.append(f"BIM graph query result (cypher: {state.get('graph_cypher')}):\n{rows}")
        if state.get("rag_answer"):
            parts.append(f"Document knowledge:\n{state['rag_answer']}")
        context = "\n\n".join(parts) if parts else "No data retrieved."

        if not have_llm():
            return {"answer": context}
        model = llm or get_llm(fast=False)
        prompt = (
            "Answer the user's question using the retrieved information below. "
            "Keep BIM graph facts and cite document sources where present.\n\n"
            f"Question: {state['query']}\n\n{context}\n\nAnswer:"
        )
        resp = model.invoke(prompt)
        return {"answer": getattr(resp, "content", str(resp)).strip()}

    def fan_out(state: RouterState) -> List[str]:
        return state["branches"]

    g = StateGraph(RouterState)
    g.add_node("route", route)
    g.add_node("graph_branch", graph_branch)
    g.add_node("rag_branch", rag_branch)
    g.add_node("compliance_branch", compliance_branch)
    g.add_node("synthesize", synthesize)
    g.set_entry_point("route")
    g.add_conditional_edges("route", fan_out,
                            {"graph_branch": "graph_branch", "rag_branch": "rag_branch",
                             "compliance_branch": "compliance_branch"})
    g.add_edge("graph_branch", "synthesize")
    g.add_edge("rag_branch", "synthesize")
    g.add_edge("compliance_branch", "synthesize")
    g.add_edge("synthesize", END)
    return g.compile()


def answer_question(query: str) -> dict:
    return build_router().invoke({"query": query})
