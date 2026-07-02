"""LangGraph subgraph for RAG: retrieve -> answer (with citations).

Shows up in LangSmith as two nodes so you can inspect what was retrieved before
the model answered.
"""
from __future__ import annotations

from typing import List, Optional, TypedDict

from langgraph.graph import END, StateGraph

from ..config import get_llm
from .prompts import RAG_ANSWER_PROMPT, format_context
from .retriever import retrieve as _retrieve


class RagState(TypedDict, total=False):
    query: str
    k: int
    passages: List[dict]
    answer: str
    citations: List[str]


def build_rag_subgraph(llm=None):
    def retrieve_node(state: RagState) -> RagState:
        passages = _retrieve(state["query"], k=state.get("k", 5))
        return {"passages": passages, "citations": [p["cite"] for p in passages]}

    def answer_node(state: RagState) -> RagState:
        passages = state.get("passages", [])
        if not passages:
            return {"answer": "No relevant passages were found in the corpus."}
        model = llm or get_llm(fast=False)
        prompt = RAG_ANSWER_PROMPT.format(
            question=state["query"], context=format_context(passages)
        )
        resp = model.invoke(prompt)
        return {"answer": getattr(resp, "content", str(resp)).strip()}

    g = StateGraph(RagState)
    g.add_node("retrieve", retrieve_node)
    g.add_node("answer", answer_node)
    g.set_entry_point("retrieve")
    g.add_edge("retrieve", "answer")
    g.add_edge("answer", END)
    return g.compile()


def build_retrieval_subgraph(retriever: str = "tree", strategy: str = "beam", llm=None):
    """Return the tree-index or naive-vector RAG subgraph, swappable by name.

    Both expose the same output keys (passages, answer, citations). `strategy`
    (greedy|beam) only applies to the tree retriever.
    """
    if retriever == "tree":
        from .tree_subgraph import build_tree_subgraph  # lazy import: avoid cycles

        return build_tree_subgraph(strategy=strategy, llm=llm)
    if retriever == "naive":
        return build_rag_subgraph(llm=llm)
    raise ValueError(f"Unknown retriever {retriever!r}; expected 'tree' or 'naive'")
