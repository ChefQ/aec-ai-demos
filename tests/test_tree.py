"""Offline, deterministic tests for the tree-index structure builder.

No API key needed: only exercises build_structure(), which parses PDF
bookmarks with pypdf. Does NOT call add_summaries()/retrieve() (those need an
LLM key).
"""
from pathlib import Path

import pytest

from aecdemos.eval.rag_eval import page_to_clause
from aecdemos.rag.tree_builder import build_structure

PDF_PATH = Path(__file__).resolve().parent.parent / "data" / "docs" / "Concrete.pdf"

pytestmark = pytest.mark.skipif(not PDF_PATH.exists(), reason="Concrete.pdf not present")


@pytest.fixture(scope="module")
def tree():
    return build_structure(PDF_PATH)


def test_tree_has_many_nodes(tree):
    assert len(tree["nodes"]) > 400


def test_tree_has_branches_and_leaves(tree):
    nodes = tree["nodes"]
    assert any(not n["is_leaf"] for n in nodes.values())
    assert any(n["is_leaf"] for n in nodes.values())


def test_non_root_nodes_have_valid_parent(tree):
    nodes = tree["nodes"]
    root_ids = set(tree["root_ids"])
    for node_id, node in nodes.items():
        if node_id in root_ids:
            assert node["parent"] is None
        else:
            assert node["parent"] is not None
            assert node["parent"] in nodes


def test_page_end_not_before_page_start(tree):
    for node in tree["nodes"].values():
        assert node["page_end"] >= node["page_start"]


def test_children_are_registered_in_node_map(tree):
    nodes = tree["nodes"]
    for node in nodes.values():
        for child_id in node["children"]:
            assert child_id in nodes
            assert nodes[child_id]["parent"] == node["id"]


def _no_same_level_overlap(nodes, node, page):
    """True if no other node at node's level (or deeper) also covers `page`.

    Sibling clauses can share a PDF page (page_end is just "next node's
    page_start"), so picking a page that's uniquely inside one node avoids an
    ambiguous fixture.
    """
    return not any(
        m["id"] != node["id"] and m["clause_no"] and m["level"] >= node["level"]
        and m["page_start"] <= page <= m["page_end"]
        for m in nodes.values()
    )


def test_page_to_clause_resolves_a_page_inside_a_leaf_node(tree):
    # Pick a leaf with a real clause number and an unambiguous mid-page (not
    # shared with a sibling leaf), so the lookup isn't trivially the only page.
    nodes = tree["nodes"]
    node = next(
        n for n in nodes.values()
        if n["is_leaf"] and n["clause_no"] and n["page_end"] > n["page_start"]
        and _no_same_level_overlap(nodes, n, (n["page_start"] + n["page_end"]) // 2)
    )
    mid_page = (node["page_start"] + node["page_end"]) // 2

    resolved = page_to_clause(tree, mid_page)

    assert resolved.startswith(node["clause_no"])


def test_page_to_clause_prefers_the_deepest_matching_node(tree):
    # A page inside a leaf also falls inside all of its ancestors' ranges
    # (same page ranges nest); page_to_clause should return the leaf's own
    # (most specific/deepest) clause, not an ancestor's broader one.
    nodes = tree["nodes"]
    node = next(
        n for n in nodes.values()
        if n["is_leaf"] and n["clause_no"] and n["parent"] is not None
        and nodes[n["parent"]]["clause_no"]
        and nodes[n["parent"]]["clause_no"] != n["clause_no"]
    )

    resolved = page_to_clause(tree, node["page_start"])

    assert resolved == node["clause_no"]
