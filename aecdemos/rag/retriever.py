"""Retrieval over the engineering-docs collection, returning citable passages."""
from __future__ import annotations

from typing import Dict, List

from .store import get_collection


def retrieve(query: str, k: int = 5) -> List[Dict]:
    """Return top-k passages as dicts: {content, source, page, score, cite}."""
    coll = get_collection()
    res = coll.query(query_texts=[query], n_results=k)
    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]
    dists = res.get("distances", [[None] * len(docs)])[0]

    out: List[Dict] = []
    for i, (doc, meta) in enumerate(zip(docs, metas)):
        src = meta.get("source", "?")
        page = meta.get("page", "?")
        out.append({
            "content": doc,
            "source": src,
            "page": page,
            "score": None if dists[i] is None else round(1 - dists[i], 3),
            "cite": f"[{i+1}] {src}, p.{page}",
        })
    return out
