"""Deterministic, offline tests for the Cypher guardrail (no API key needed)."""
import pytest

from aecdemos.guardrail import verify_cypher_query


# ---- queries that MUST be approved ---------------------------------------
GOOD = [
    "MATCH (b:Beam) RETURN count(b) AS n",
    "MATCH (s:Storey)-[:CONTAINS]->(c:`Column`) WHERE s.name='Level 3' RETURN count(c)",
    "MATCH (c:`Column`)-[:MADE_OF]->(m:Material) WHERE m.compressive_strength_mpa = 35 RETURN c.name LIMIT 50",
    "MATCH (c:`Column`)-[:REINFORCED_BY]->(r:Rebar) RETURN c.name, count(r) LIMIT 100",
]

# ---- queries that MUST be blocked, with the check that should catch them ---
BAD = [
    ("CREATE (w:Wall {id:'x'}) RETURN w", "safety_passed"),
    ("MATCH (w:Wall) DETACH DELETE w", "safety_passed"),
    ("MATCH (w:Wall) SET w.height = 3 RETURN w", "safety_passed"),
    ("MATCH (g:Gremlin) RETURN g", "schema_passed"),
    ("MATCH (w:Wall)-[:HAUNTS]->(x) RETURN w", "schema_passed"),
    ("MATCH (w:Wall) WHERE w.id = '1'", "syntax_passed"),  # no RETURN
    ("MATCH (w:Wall RETURN w", "syntax_passed"),           # unbalanced paren
    ("MATCH (w:Wall) CALL apoc.path.expand(w) RETURN w", "engine_compatibility_passed"),
    ("MATCH (a:Wall)-[*]->(b:Wall) RETURN a, b", "engine_compatibility_passed"),
    ("MATCH (a:Wall)-[*1..50]->(b:Wall) RETURN a LIMIT 10", "complexity_passed"),
]


@pytest.mark.parametrize("q", GOOD)
def test_good_queries_approved(q):
    r = verify_cypher_query(q)
    assert r.approved, f"expected approval but got issues: {r.issues}"


@pytest.mark.parametrize("q,failed_check", BAD)
def test_bad_queries_blocked(q, failed_check):
    r = verify_cypher_query(q)
    assert not r.approved, f"expected block for: {q}"
    assert getattr(r, failed_check) is False, (
        f"expected {failed_check}=False for {q!r}; result={r.to_dict()}"
    )


def test_empty_query_blocked():
    r = verify_cypher_query("   ")
    assert not r.approved


def test_missing_limit_is_warning_not_block():
    r = verify_cypher_query("MATCH (w:Wall) RETURN w.id")
    assert r.approved
    assert any("LIMIT" in w for w in r.warnings)
