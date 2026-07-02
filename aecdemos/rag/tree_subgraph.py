"""LangGraph subgraph for tree-index RAG: navigate -> answer (with citations).

Output state matches aecdemos.rag.subgraph.build_rag_subgraph (passages, answer,
citations) so the two retrievers are swappable.
"""
from __future__ import annotations

from typing import List, TypedDict

from langgraph.graph import END, StateGraph

from ..config import get_llm
from .prompts import RAG_ANSWER_PROMPT, format_context
from .tree_retriever import retrieve as _tree_retrieve


class TreeRagState(TypedDict, total=False):
    query: str
    k: int
    passages: List[dict]
    answer: str
    citations: List[str]


def build_tree_subgraph(strategy: str = "beam", llm=None):
    def navigate_node(state: TreeRagState) -> TreeRagState:
        passages = _tree_retrieve(state["query"], strategy=strategy)
        return {"passages": passages, "citations": [p["cite"] for p in passages]}

    def answer_node(state: TreeRagState) -> TreeRagState:
        passages = state.get("passages", [])
        if not passages:
            return {"answer": "No relevant passages were found in the corpus."}
        model = llm or get_llm(fast=False)
        prompt = RAG_ANSWER_PROMPT.format(
            question=state["query"], context=format_context(passages)
        )
        resp = model.invoke(prompt)
        return {"answer": getattr(resp, "content", str(resp)).strip()}

    g = StateGraph(TreeRagState)
    g.add_node("navigate", navigate_node)
    g.add_node("answer", answer_node)
    g.set_entry_point("navigate")
    g.add_edge("navigate", "answer")
    g.add_edge("answer", END)
    return g.compile()
