"""Build a structure-aware tree index from a PDF's bookmark outline.

Two phases:
  1. build_structure()  — pure pypdf parsing, NO LLM. Fully testable offline.
  2. add_summaries()    — SIZE-AWARE Option B summaries using the CHEAP model.

See TREE_INDEX.md at the repo root for the design rationale.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional

from ..config import DATA_DIR, get_llm

log = logging.getLogger("RAG_TREE_BUILDER")

TREE_DIR = DATA_DIR / "tree"

# Size-aware Option B: leaves longer than this get a summary too (see TREE_INDEX.md §11a).
LONG_LEAF_CHARS = 2000

_CLAUSE_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)*)\b")


def _parse_clause_no(title: str) -> str:
    m = _CLAUSE_RE.match(title or "")
    return m.group(1) if m else ""


def _flatten_outline(outline, depth: int = 0, parent: Optional[str] = None,
                      counter: Optional[List[int]] = None, flat: Optional[List[dict]] = None):
    """Flatten pypdf's nested-list outline into document order, tracking depth.

    pypdf convention: a nested list immediately following an item in the outer
    list is that item's set of children.
    """
    if counter is None:
        counter = [0]
    if flat is None:
        flat = []

    last_id = None
    for entry in outline:
        if isinstance(entry, list):
            # Children of the previously seen sibling at this level.
            if last_id is not None:
                _flatten_outline(entry, depth + 1, last_id, counter, flat)
            continue
        node_id = f"n{counter[0]}"
        counter[0] += 1
        flat.append({"id": node_id, "dest": entry, "depth": depth, "parent": parent})
        last_id = node_id
    return flat


def build_structure(pdf_path) -> dict:
    """Parse the PDF outline into a node tree. No LLM calls — offline-testable."""
    from pypdf import PdfReader

    pdf_path = Path(pdf_path)
    reader = PdfReader(str(pdf_path))
    outline = reader.outline or []
    n_pages = len(reader.pages)

    flat = _flatten_outline(outline)

    # Resolve page_start for every node.
    for item in flat:
        try:
            item["page_start"] = reader.get_destination_page_number(item["dest"])
        except Exception as exc:  # pragma: no cover
            log.warning("failed to resolve destination for %r: %s", item["dest"].title, exc)
            item["page_start"] = 0

    # page_end = page_start of the NEXT node in document order, clamped.
    nodes: Dict[str, dict] = {}
    children_map: Dict[str, List[str]] = {item["id"]: [] for item in flat}
    for item in flat:
        if item["parent"] is not None:
            children_map[item["parent"]].append(item["id"])

    for i, item in enumerate(flat):
        node_id = item["id"]
        title = item["dest"].title or ""
        page_start = item["page_start"]
        if i + 1 < len(flat):
            page_end = flat[i + 1]["page_start"]
        else:
            page_end = n_pages - 1
        page_end = max(page_end, page_start)
        page_end = min(page_end, n_pages - 1)

        text_parts = []
        for p in range(page_start, page_end + 1):
            try:
                text_parts.append(reader.pages[p].extract_text() or "")
            except Exception as exc:  # pragma: no cover
                log.warning("failed to extract text p.%d: %s", p, exc)
        text = "\n".join(text_parts)

        children = children_map[node_id]
        nodes[node_id] = {
            "id": node_id,
            "clause_no": _parse_clause_no(title),
            "title": title.strip(),
            "level": item["depth"],
            "page_start": page_start,
            "page_end": page_end,
            "parent": item["parent"],
            "children": children,
            "text": text,
            "is_leaf": len(children) == 0,
            "summary": None,
        }

    root_ids = [item["id"] for item in flat if item["parent"] is None]

    return {"doc": pdf_path.stem, "nodes": nodes, "root_ids": root_ids}


def _post_order(tree: dict) -> List[str]:
    """Return node ids ordered so every child appears before its parent."""
    nodes = tree["nodes"]
    order: List[str] = []
    visited = set()

    def visit(node_id: str):
        if node_id in visited:
            return
        visited.add(node_id)
        for child_id in nodes[node_id]["children"]:
            visit(child_id)
        order.append(node_id)

    for root_id in tree["root_ids"]:
        visit(root_id)
    return order


_BRANCH_SUMMARY_PROMPT = """Summarize what is contained in this section of a structural
design code, in 1-2 sentences, so an engineer can decide whether to look inside it.

Section title: {title}

Subsections:
{child_lines}

Opening text:
{intro}

Respond with ONLY the 1-2 sentence summary, no preamble.
"""

_LEAF_SUMMARY_PROMPT = """Summarize the following clause from a structural design code
in 1-2 sentences.

Clause text:
{text}

Respond with ONLY the 1-2 sentence summary, no preamble.
"""


def add_summaries(tree: dict, long_leaf_chars: int = LONG_LEAF_CHARS) -> dict:
    """Generate size-aware Option B summaries with the CHEAP model.

    Children are summarized before parents so branch summaries can reference
    child summaries. Robust to LLM errors: falls back to the node title.
    """
    nodes = tree["nodes"]
    llm = get_llm(fast=True)

    for node_id in _post_order(tree):
        node = nodes[node_id]
        try:
            if node["is_leaf"]:
                if len(node["text"]) > long_leaf_chars:
                    prompt = _LEAF_SUMMARY_PROMPT.format(text=node["text"][:6000])
                    resp = llm.invoke(prompt)
                    node["summary"] = getattr(resp, "content", str(resp)).strip()
                else:
                    node["summary"] = None
            else:
                child_lines = "\n".join(
                    f"- {nodes[c]['title']}" + (f" — {nodes[c]['summary']}" if nodes[c]["summary"] else "")
                    for c in node["children"]
                )
                prompt = _BRANCH_SUMMARY_PROMPT.format(
                    title=node["title"],
                    child_lines=child_lines or "(none)",
                    intro=node["text"][:500],
                )
                resp = llm.invoke(prompt)
                node["summary"] = getattr(resp, "content", str(resp)).strip()
        except Exception as exc:
            log.warning("summary failed for %s (%s): %s", node_id, node["title"], exc)
            node["summary"] = node["title"]

    return tree


def _cache_path(pdf_path) -> Path:
    return TREE_DIR / f"{Path(pdf_path).stem}.json"


def build_tree(pdf_path, rebuild: bool = False) -> dict:
    """Load the cached tree, or build (structure + summaries) and cache it."""
    cache_path = _cache_path(pdf_path)
    if cache_path.exists() and not rebuild:
        return json.loads(cache_path.read_text(encoding="utf-8"))

    tree = build_structure(pdf_path)
    tree = add_summaries(tree)

    TREE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(tree, indent=2), encoding="utf-8")
    return tree
