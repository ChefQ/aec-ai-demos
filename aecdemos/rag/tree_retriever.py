"""Structure-aware tree retrieval: pure-reasoning greedy descent (NO embeddings).

An LLM (the SMART model) walks the document's own table-of-contents tree,
reading node summaries/text snippets to decide which branch to open next —
instead of nearest-neighbour search over chunk embeddings.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Dict, List, Optional

from ..config import DOCS_DIR, get_llm, have_llm
from .tree_builder import build_tree
from .tree_prompts import NAVIGATE_BEAM_PROMPT, NAVIGATE_PROMPT

log = logging.getLogger("RAG_TREE_RETRIEVER")

DEFAULT_PDF = DOCS_DIR / "Concrete.pdf"

_MAX_RESULTS = 5
_CANDIDATE_SNIPPET_CHARS = 300
BEAM_WIDTH = 3


def _candidate_line(node: dict) -> str:
    clause = node["clause_no"] or "-"
    desc = node["summary"] if node.get("summary") else node["text"][:_CANDIDATE_SNIPPET_CHARS]
    desc = " ".join((desc or "").split())
    # NOTE: emit the bare id as its own token (not "id=n45") — models otherwise
    # sometimes echo the "id=" label back as part of the id string itself.
    return f"- {node['id']} | clause={clause} | title={node['title']!r}: {desc}"


_ID_TOKEN_RE = re.compile(r"n\d+")


def _clean_id(raw_id: str) -> str:
    """Extract a bare node id (e.g. "n45") even if the model wrapped/prefixed it
    (e.g. "id=n45", "id: n45")."""
    if not isinstance(raw_id, str):
        return ""
    m = _ID_TOKEN_RE.search(raw_id)
    return m.group(0) if m else raw_id.strip()


def _strip_json_fence(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"```\s*$", "", text)
    return text.strip()


def _parse_navigate_response(raw: str) -> dict:
    """Robust JSON parsing: strip code fences, fall back to no-op on failure."""
    text = _strip_json_fence(raw)
    try:
        data = json.loads(text)
        return {
            "descend": [_clean_id(i) for i in (data.get("descend", []) or [])],
            "stop_here": [_clean_id(i) for i in (data.get("stop_here", []) or [])],
            "reasoning": data.get("reasoning", ""),
        }
    except Exception as exc:
        log.warning("failed to parse navigate response, treating as no-op: %s | raw=%r", exc, raw)
        return {"descend": [], "stop_here": [], "reasoning": ""}


def _parse_beam_response(raw: str) -> dict:
    """Robust JSON parsing for the beam-search navigate prompt."""
    text = _strip_json_fence(raw)
    try:
        data = json.loads(text)
        return {
            "keep": [_clean_id(i) for i in (data.get("keep", []) or [])],
            "answer": [_clean_id(i) for i in (data.get("answer", []) or [])],
            "reasoning": data.get("reasoning", ""),
        }
    except Exception as exc:
        log.warning("failed to parse beam response, treating as no-op: %s | raw=%r", exc, raw)
        return {"keep": [], "answer": [], "reasoning": ""}


def _passage_from_node(node: dict, source: str) -> dict:
    clause = node["clause_no"] or node["title"]
    title = node["title"]
    page_1based = node["page_start"] + 1
    if node["clause_no"]:
        cite = f"§{node['clause_no']} {title} (p.{page_1based})"
    else:
        cite = f"{title} (p.{page_1based})"
    return {
        "content": node["text"],
        "source": source,
        "clause": clause,
        "page": page_1based,
        "cite": cite,
    }


def _navigate_select(model, query: str, candidates: List[dict], beam: int) -> dict:
    """One smart-model call: which candidates to keep exploring vs. answer with.

    Used by the beam-search descent. Returns {"keep": [...], "answer": [...]}
    with ids already cleaned and filtered to real candidate ids.
    """
    candidate_ids = {n["id"] for n in candidates}
    candidate_block = "\n".join(_candidate_line(n) for n in candidates)
    prompt = NAVIGATE_BEAM_PROMPT.format(question=query, candidates=candidate_block, beam=beam)
    try:
        resp = model.invoke(prompt)
        raw = getattr(resp, "content", str(resp))
    except Exception as exc:
        log.warning("navigate (beam) LLM call failed: %s", exc)
        return {"keep": [], "answer": []}
    decision = _parse_beam_response(raw)
    return {
        "keep": [i for i in decision["keep"] if i in candidate_ids][:beam],
        "answer": [i for i in decision["answer"] if i in candidate_ids],
    }


def _dedup(ids: List[str]) -> List[str]:
    seen = set()
    out = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def _descend_greedy(
    query: str,
    tree: dict,
    model,
    max_depth: int = 5,
    max_calls: int = 10,
) -> List[str]:
    """Greedy reasoning-based descent: follow the single best branch(es) down.

    Returns a list of result node ids (order preserved, not yet deduped/capped).
    """
    nodes = tree["nodes"]
    frontier = list(tree["root_ids"])
    result_ids: List[str] = []
    last_descend: List[str] = []
    calls = 0
    depth = 0

    while frontier and depth < max_depth and calls < max_calls and len(result_ids) < _MAX_RESULTS:
        candidates = [nodes[nid] for nid in frontier if nid in nodes]
        if not candidates:
            break
        candidate_block = "\n".join(_candidate_line(n) for n in candidates)
        prompt = NAVIGATE_PROMPT.format(question=query, candidates=candidate_block)

        try:
            resp = model.invoke(prompt)
            raw = getattr(resp, "content", str(resp))
        except Exception as exc:
            log.warning("navigate LLM call failed: %s", exc)
            break
        calls += 1

        decision = _parse_navigate_response(raw)
        stop_ids = [i for i in decision["stop_here"] if i in nodes]
        descend_ids = [i for i in decision["descend"] if i in nodes][:2]

        for sid in stop_ids:
            if sid not in result_ids:
                result_ids.append(sid)

        if not descend_ids:
            break

        last_descend = descend_ids
        next_frontier: List[str] = []
        for did in descend_ids:
            next_frontier.extend(nodes[did]["children"])
        frontier = next_frontier
        depth += 1

    if not result_ids:
        # Fall back to the best leaf under the last descended branch, or its
        # first children, so the user always gets something.
        for did in last_descend:
            node = nodes[did]
            if node["is_leaf"]:
                result_ids.append(did)
            elif node["children"]:
                result_ids.append(node["children"][0])
        if not result_ids and last_descend:
            result_ids = last_descend[:1]

    return result_ids


def _descend_beam(
    query: str,
    tree: dict,
    model,
    beam: int = BEAM_WIDTH,
    max_depth: int = 5,
    max_calls: int = 12,
) -> List[str]:
    """Beam-search descent: keep several branches alive at once.

    `keep` may hold up to `beam` nodes spanning DIFFERENT branches of the
    frontier, so a good sibling stays alive even if another branch looks
    tempting at first glance — implicit backtracking, unlike greedy descent.
    """
    nodes = tree["nodes"]
    frontier = list(tree["root_ids"])
    results: List[str] = []
    last_candidates: List[str] = list(frontier)
    calls = 0

    for _ in range(max_depth):
        if not frontier or calls >= max_calls:
            break
        candidates = [nodes[nid] for nid in frontier if nid in nodes]
        if not candidates:
            break
        last_candidates = [n["id"] for n in candidates]

        sel = _navigate_select(model, query, candidates, beam)
        calls += 1
        results += sel["answer"]

        next_frontier: List[str] = []
        for cid in sel["keep"]:
            node = nodes.get(cid)
            if not node:
                continue
            if node["children"]:
                next_frontier += node["children"]
            else:
                results.append(cid)  # a kept leaf is itself a candidate answer
        frontier = next_frontier

        if len(set(results)) >= _MAX_RESULTS:
            break

    results = _dedup(results)
    if not results:
        # Fall back to the top candidates seen in the last round explored.
        results = last_candidates[:beam]
    return results


def retrieve(
    query: str,
    tree: Optional[dict] = None,
    pdf_path=None,
    max_depth: int = 5,
    max_calls: int = 10,
    strategy: str = "beam",
) -> List[Dict]:
    """Reasoning-based descent over the document tree (greedy or beam search).

    Returns a list of passages: {content, source, clause, page, cite}.
    """
    if not have_llm():
        raise RuntimeError(
            "Tree retrieval needs an LLM (navigation is pure reasoning, no embeddings). "
            "Copy .env.example to .env and add your key."
        )

    pdf_path = pdf_path or DEFAULT_PDF
    tree = tree or build_tree(pdf_path)
    nodes = tree["nodes"]
    source = f"{tree['doc']}.pdf"

    model = get_llm(fast=False)

    if strategy == "greedy":
        result_ids = _descend_greedy(query, tree, model, max_depth=max_depth, max_calls=max_calls)
    elif strategy == "beam":
        result_ids = _descend_beam(query, tree, model, max_depth=max_depth,
                                    max_calls=max(max_calls, 12))
    else:
        raise ValueError(f"Unknown strategy {strategy!r}; expected 'greedy' or 'beam'")

    result_ids = _dedup(result_ids)
    passages = [_passage_from_node(nodes[nid], source) for nid in result_ids[:_MAX_RESULTS]]
    return passages
