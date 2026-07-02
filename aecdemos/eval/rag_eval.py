"""RAG evaluation harness.

Metrics (all computable offline, no LLM required):
  * retrieval_recall  — fraction of questions where retrieved passages contain
    the expected keywords (a proxy for "did we retrieve the right context?").
  * answer_coverage   — fraction of expected keywords present in the final answer
    (only when an LLM key is available to generate answers).
  * latency_ms        — mean end-to-end latency.

run_compare() additionally scores CLAUSE-level precision (did retrieval land
on the right clause, not just any passage with the right keywords):
  * clause_hit@k           — any of the top-k passages resolves to the
    expected clause (via each node's own clause_no, or page_to_clause() for
    the naive/page-only retriever).
  * top1_clause_precision  — the FIRST passage resolves to the expected clause.

Data sources:
  * default: shipped curated CSA A23.3 concrete-design QA set (offline). The
    corpus is Concrete.pdf, so this replaced the older bridge-themed set
    (aecdemos/eval/eval_sets/curated_bridge_qa.json, now unused/stale).
  * optional: RAGalyst-QAC bridge-engineering split from Hugging Face, if the
    `datasets` package is installed (`--dataset ragalyst`).
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Dict, List

from ..config import have_llm
from ..rag.retriever import retrieve

log = logging.getLogger("RAG_EVAL")

# The corpus is CSA A23.3 (Concrete.pdf); the concrete QA set is the current
# default. The old bridge set is stale (left unused, not deleted).
CURATED = Path(__file__).with_name("eval_sets") / "curated_concrete_qa.json"


def load_curated() -> List[Dict]:
    return json.loads(CURATED.read_text(encoding="utf-8"))


def load_ragalyst(n: int = 25) -> List[Dict]:
    """Load the bridge-engineering split of RAGalyst-QAC (needs `datasets`)."""
    try:
        from datasets import load_dataset
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("pip install datasets to use --dataset ragalyst") from exc
    ds = load_dataset("hoskerelab/ragalyst-qac", split="train")
    items = []
    for row in ds:
        if "bridge" in str(row.get("domain", "")).lower():
            q = row.get("question")
            ans = row.get("answer", "")
            kws = [w for w in ans.split() if len(w) > 6][:4]
            items.append({"question": q, "expect_keywords": kws, "topic": "bridge"})
        if len(items) >= n:
            break
    return items


def _passages_contain(passages: List[Dict], keywords: List[str]) -> bool:
    blob = " ".join(p["content"].lower() for p in passages)
    return any(kw.lower() in blob for kw in keywords)


def page_to_clause(tree: Dict, page: int) -> str:
    """Return the clause_no of the DEEPEST tree node whose [page_start,
    page_end] range contains `page` (0-based, matching the tree's own paging).

    Used to resolve naive-retriever passages (page-only) to a clause number,
    so both retrievers can be scored on the same "right clause?" metric.
    """
    best = ""
    best_level = -1
    for node in tree["nodes"].values():
        if node["page_start"] <= page <= node["page_end"] and node["clause_no"]:
            if node["level"] > best_level:
                best_level = node["level"]
                best = node["clause_no"]
    return best


def run_eval(dataset: str = "curated", k: int = 5, with_answers: bool = False) -> Dict:
    items = load_ragalyst() if dataset == "ragalyst" else load_curated()
    rag_sub = None
    if with_answers and have_llm():
        from ..rag.subgraph import build_rag_subgraph
        rag_sub = build_rag_subgraph()

    results, hits, cov_num, cov_den, latencies = [], 0, 0, 0, []
    for item in items:
        t0 = time.time()
        passages = retrieve(item["question"], k=k)
        kws = item.get("expect_keywords", [])
        hit = _passages_contain(passages, kws)
        hits += hit

        answer = None
        if rag_sub is not None:
            out = rag_sub.invoke({"query": item["question"], "k": k})
            answer = out.get("answer", "")
            for kw in kws:
                cov_den += 1
                cov_num += kw.lower() in answer.lower()

        latencies.append((time.time() - t0) * 1000)
        results.append({
            "question": item["question"],
            "retrieval_hit": hit,
            "top_sources": [p["cite"] for p in passages[:3]],
            "answer": (answer[:200] + "…") if answer else None,
        })

    n = len(items)
    return {
        "dataset": dataset,
        "n": n,
        "retrieval_recall": round(hits / n, 3) if n else 0.0,
        "answer_coverage": round(cov_num / cov_den, 3) if cov_den else None,
        "mean_latency_ms": round(sum(latencies) / n, 1) if n else 0.0,
        "results": results,
    }


def _resolve_clauses_naive(passages: List[Dict], tree: Dict) -> List[str]:
    return [page_to_clause(tree, p["page"]) for p in passages if p.get("page") is not None]


def _resolve_clauses_tree(passages: List[Dict]) -> List[str]:
    return [p["clause"] for p in passages if p.get("clause")]


def _clause_metrics(resolved: List[str], expect_clause: str) -> Dict:
    """clause_hit: any resolved clause matches; top1_clause: the first does."""
    if not expect_clause:
        return {"clause_hit": None, "top1_clause": None}
    clause_hit = any(c.startswith(expect_clause) for c in resolved)
    top1_clause = bool(resolved) and resolved[0].startswith(expect_clause)
    return {"clause_hit": clause_hit, "top1_clause": top1_clause}


def _run_one_retriever(name: str, items: List[Dict], k: int, tree: Dict) -> Dict:
    """Run a single retriever (naive | tree-greedy | tree-beam) over `items`.

    Returns per-item rows plus aggregate keyword_recall / clause_hit@k /
    top1_clause_precision. Clause metrics only count questions that have a
    non-empty expect_clause.
    """
    from ..rag.tree_retriever import retrieve as tree_retrieve

    rows = []
    kw_hits = 0
    clause_hits = 0
    top1_hits = 0
    clause_n = 0

    for item in items:
        kws = item.get("expect_keywords", [])
        expect_clause = item.get("expect_clause", "")

        try:
            if name == "naive":
                passages = retrieve(item["question"], k=k)
                resolved = _resolve_clauses_naive(passages, tree)
            else:
                strategy = "greedy" if name == "tree-greedy" else "beam"
                passages = tree_retrieve(item["question"], tree=tree, strategy=strategy)
                resolved = _resolve_clauses_tree(passages)
        except Exception as exc:  # pragma: no cover
            log.warning("%s retrieval failed for %r: %s", name, item["question"], exc)
            passages, resolved = [], []

        kw_hit = _passages_contain(passages, kws)
        kw_hits += kw_hit

        cm = _clause_metrics(resolved, expect_clause)
        if cm["clause_hit"] is not None:
            clause_n += 1
            clause_hits += cm["clause_hit"]
            top1_hits += cm["top1_clause"]

        rows.append({
            "question": item["question"],
            "keyword_hit": kw_hit,
            "clause_hit": cm["clause_hit"],
            "top1_clause": cm["top1_clause"],
            "sources": [p["cite"] for p in passages[:3]],
        })

    n = len(items)
    return {
        "retriever": name,
        "rows": rows,
        "keyword_recall": round(kw_hits / n, 3) if n else 0.0,
        "clause_hit@k": round(clause_hits / clause_n, 3) if clause_n else None,
        "top1_clause_precision": round(top1_hits / clause_n, 3) if clause_n else None,
    }


def run_compare(dataset: str = "curated", k: int = 5) -> Dict:
    """Run naive, tree-greedy, and tree-beam retrieval on the same question
    set; compare keyword recall AND clause-level correctness.

    Tree retrieval needs an LLM (pure reasoning navigation); naive retrieval
    does not. Clause metrics resolve every passage (tree: its own clause_no;
    naive: page_to_clause) to a clause number so both retrievers are scored
    the same way.
    """
    from ..rag.tree_builder import build_tree
    from ..rag.tree_retriever import DEFAULT_PDF

    items = load_ragalyst() if dataset == "ragalyst" else load_curated()
    tree = build_tree(DEFAULT_PDF)

    per_retriever = [_run_one_retriever(name, items, k, tree)
                      for name in ("naive", "tree-greedy", "tree-beam")]

    return {
        "dataset": dataset,
        "n": len(items),
        "k": k,
        "retrievers": per_retriever,
    }
