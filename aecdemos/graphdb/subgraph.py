"""LangGraph subgraph for the BIM text-to-Cypher pipeline.

Each stage is a separate node so the LangSmith trace shows the full flow:

    generate_cypher -> verify -> (execute | blocked)

The guardrail sits between generation and execution — the whole point of the
demo is that a rejected query never reaches the database.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict

from langgraph.graph import END, StateGraph

from .text_to_cypher import TextToCypherAssistant


class GraphQueryState(TypedDict, total=False):
    query: str
    cypher_query: Optional[str]
    reasoning: str
    confidence: float
    verification: Optional[dict]
    approved: bool
    documents: List[dict]
    rows: List[list]
    columns: List[str]
    row_count: int
    error: Optional[str]


def build_graph_subgraph(assistant: Optional[TextToCypherAssistant] = None):
    assistant = assistant or TextToCypherAssistant()

    def generate_cypher(state: GraphQueryState) -> GraphQueryState:
        gen = assistant.generate_cypher(state["query"])
        return {"cypher_query": gen.get("cypher"),
                "reasoning": gen.get("reasoning", ""),
                "confidence": gen.get("confidence", 0.0)}

    def verify(state: GraphQueryState) -> GraphQueryState:
        cypher = state.get("cypher_query")
        if not cypher:
            return {"approved": False, "error": "No Cypher generated",
                    "verification": None}
        verdict = assistant.verifier.verify(cypher)
        return {"approved": verdict.approved, "verification": verdict.to_dict(),
                "error": None if verdict.approved
                else "Guardrail blocked: " + "; ".join(verdict.issues)}

    def execute(state: GraphQueryState) -> GraphQueryState:
        ex = assistant.execute_and_format(state["cypher_query"])
        return {"documents": ex.get("documents", []),
                "rows": ex.get("rows", []), "columns": ex.get("columns", []),
                "row_count": ex.get("row_count", 0), "error": ex.get("error")}

    def blocked(state: GraphQueryState) -> GraphQueryState:
        return {"documents": [], "row_count": 0}

    def route_after_verify(state: GraphQueryState) -> str:
        return "execute" if state.get("approved") else "blocked"

    g = StateGraph(GraphQueryState)
    g.add_node("generate_cypher", generate_cypher)
    g.add_node("verify", verify)
    g.add_node("execute", execute)
    g.add_node("blocked", blocked)
    g.set_entry_point("generate_cypher")
    g.add_edge("generate_cypher", "verify")
    g.add_conditional_edges("verify", route_after_verify,
                            {"execute": "execute", "blocked": "blocked"})
    g.add_edge("execute", END)
    g.add_edge("blocked", END)
    return g.compile()
