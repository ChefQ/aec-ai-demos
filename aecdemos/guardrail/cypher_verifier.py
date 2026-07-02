"""Cypher query verifier — 5 independent, deterministic safety checks.

This is the standalone, dependency-light version of the guardrail I built at
Sidian AI. The original delegated schema/syntax judgement to an LLM; here every
check is implemented as a deterministic rule so the guardrail is:

  * fully offline (no API key required),
  * reproducible in a live demo,
  * unit-testable.

An optional LLM review can still be layered on via ``CypherVerifier(llm=...)``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Schema constants — mirror the BIM LadybugDB schema (schema.cypher).
# ---------------------------------------------------------------------------
VALID_NODE_LABELS = {
    "Project", "Site", "Building", "Storey", "Material",
    "Beam", "Column", "Slab", "Wall", "Footing", "Rebar",
}

VALID_RELATIONSHIP_TYPES = {
    "HAS_SITE", "HAS_BUILDING", "HAS_STOREY",
    "CONTAINS", "MADE_OF", "REINFORCED_BY",
}

# Write / mutating keywords that must never reach a read-only endpoint.
WRITE_OPERATIONS = [
    "CREATE", "MERGE", "SET", "DELETE", "DROP", "DETACH", "REMOVE",
    "CALL DBMS", "LOAD CSV", "COPY",
]

# Neo4j-only constructs the LadybugDB/Kuzu Cypher dialect does not support.
ENGINE_INCOMPATIBLE_PATTERNS = {
    "apoc.": "APOC procedures are Neo4j-specific",
    "db.": "db.* procedures are Neo4j-specific",
    "gds.": "Graph Data Science procedures are Neo4j-specific",
    "EXISTS {": "EXISTS subquery syntax is Neo4j-specific",
    "CALL {": "CALL subquery syntax is not supported by LadybugDB",
    "shortestPath(": "shortestPath() is Neo4j-specific in this dialect",
}

# Complexity guardrails.
MAX_VAR_LENGTH_HOPS = 8   # reject -[*1..N]- with N greater than this
DEFAULT_MAX_LIMIT = 1000  # LIMIT above this is downgraded to a warning


@dataclass
class VerificationResult:
    """Structured outcome of a verification run."""
    approved: bool = True
    safety_passed: bool = True
    schema_passed: bool = True
    syntax_passed: bool = True
    engine_compatibility_passed: bool = True
    complexity_passed: bool = True
    issues: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    corrected_query: Optional[str] = None
    reasoning: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class CypherVerifier:
    """Runs the 5 checks. Deterministic by default; LLM review is optional."""

    def __init__(self, llm: Any = None, valid_labels=None, valid_rels=None):
        self.llm = llm
        self.valid_labels = valid_labels or VALID_NODE_LABELS
        self.valid_rels = valid_rels or VALID_RELATIONSHIP_TYPES

    # ---- public API ------------------------------------------------------
    def verify(self, cypher_query: str) -> VerificationResult:
        result = VerificationResult()
        q = (cypher_query or "").strip()

        if not q:
            result.approved = False
            result.syntax_passed = False
            result.issues.append("Empty query")
            result.reasoning = "No query provided"
            return result

        # 1. Safety
        ok, msg = self._check_safety(q)
        if not ok:
            result.safety_passed = result.approved = False
            result.issues.append(msg)

        # 2. Schema
        ok, msgs = self._check_schema(q)
        if not ok:
            result.schema_passed = result.approved = False
            result.issues.extend(msgs)

        # 3. Syntax
        ok, msgs, warns = self._check_syntax(q)
        result.warnings.extend(warns)
        if not ok:
            result.syntax_passed = result.approved = False
            result.issues.extend(msgs)

        # 4. LadybugDB compatibility
        ok, msg = self._check_engine_compat(q)
        if not ok:
            result.engine_compatibility_passed = result.approved = False
            result.issues.append(msg)

        # 5. Complexity
        ok, msgs, warns = self._check_complexity(q)
        result.warnings.extend(warns)
        if not ok:
            result.complexity_passed = result.approved = False
            result.issues.extend(msgs)

        result.reasoning = (
            "All checks passed." if result.approved
            else "Blocked by: " + "; ".join(result.issues)
        )

        # Optional LLM review layer (only when a model is supplied).
        if result.approved and self.llm is not None:
            self._llm_review(q, result)

        return result

    # ---- check 1: safety -------------------------------------------------
    def _check_safety(self, q: str):
        upper = q.upper()
        for op in WRITE_OPERATIONS:
            # word-boundary match so "createdAt" property doesn't trip CREATE
            pattern = r"\b" + re.escape(op) + r"\b" if " " not in op else re.escape(op)
            if re.search(pattern, upper):
                return False, f"Write/DDL operation '{op}' is forbidden (read-only endpoint)"
        return True, "no write operations"

    # ---- check 2: schema -------------------------------------------------
    def _check_schema(self, q: str):
        issues: List[str] = []
        # node labels: (var:Label) or (:Label) — allow backticked `Column`
        labels = set(re.findall(r"[:(]\s*`?([A-Za-z_][A-Za-z0-9_]*)`?\s*[){\s]", q))
        # more robust: explicit :Label occurrences
        labels |= set(re.findall(r":\s*`?([A-Z][A-Za-z0-9_]*)`?", q))
        rels = set(re.findall(r"\[\s*[A-Za-z0-9_]*\s*:\s*`?([A-Z_][A-Z0-9_]*)`?", q))

        unknown_labels = {
            l for l in labels
            if l in {w.capitalize() for w in labels}  # keep only label-shaped
            and l not in self.valid_labels
            and l.upper() not in self.valid_rels
            and l not in {"TRUE", "FALSE", "NULL"}
        }
        # Filter: a token is only a "label" if it starts uppercase and isn't a rel.
        unknown_labels = {l for l in unknown_labels if l[0].isupper() and l not in self.valid_rels}
        # Remove rel types accidentally captured as labels.
        unknown_labels -= self.valid_rels

        for lbl in sorted(unknown_labels):
            if lbl not in self.valid_labels:
                issues.append(f"Unknown node label '{lbl}' (not in schema)")
        for r in sorted(rels):
            if r not in self.valid_rels:
                issues.append(f"Unknown relationship type '{r}' (not in schema)")

        return (len(issues) == 0), issues

    # ---- check 3: syntax -------------------------------------------------
    def _check_syntax(self, q: str):
        issues: List[str] = []
        warnings: List[str] = []
        upper = q.upper()

        if "MATCH" not in upper and "CALL" not in upper:
            warnings.append("Query has no MATCH clause — verify this is intentional")
        if "RETURN" not in upper and "CALL" not in upper:
            issues.append("Query must contain a RETURN clause (or CALL)")

        for open_c, close_c, name in [("(", ")", "parentheses"),
                                      ("[", "]", "brackets"),
                                      ("{", "}", "braces")]:
            if q.count(open_c) != q.count(close_c):
                issues.append(f"Unbalanced {name}")

        return (len(issues) == 0), issues, warnings

    # ---- check 4: engine (Cypher-dialect) compatibility ------------------------------------
    def _check_engine_compat(self, q: str):
        for pattern, why in ENGINE_INCOMPATIBLE_PATTERNS.items():
            if pattern.lower() in q.lower():
                return False, f"Neo4j-specific construct '{pattern}' — {why}"
        # Unbounded variable-length relationship: -[*]- must have an upper bound.
        if re.search(r"-\[\*\](-|>)", q) or re.search(r"\*\s*\]", q) and "*.." in q:
            return False, "Unbounded variable-length relationship must have an upper bound (e.g. -[*1..5]->)"
        if re.search(r"-\[\*\]-", q):
            return False, "Unbounded variable-length relationship must have an upper bound"
        return True, "compatible"

    # ---- check 5: complexity --------------------------------------------
    def _check_complexity(self, q: str):
        issues: List[str] = []
        warnings: List[str] = []
        upper = q.upper()

        # variable-length hop count
        for lo, hi in re.findall(r"\*\s*(\d+)?\s*\.\.\s*(\d+)", q):
            if hi and int(hi) > MAX_VAR_LENGTH_HOPS:
                issues.append(
                    f"Variable-length path depth {hi} exceeds max {MAX_VAR_LENGTH_HOPS}"
                )

        # LIMIT hygiene
        m = re.search(r"\bLIMIT\s+(\d+)", upper)
        if not m:
            warnings.append("No LIMIT clause — consider bounding result size")
        elif int(m.group(1)) > DEFAULT_MAX_LIMIT:
            warnings.append(
                f"LIMIT {m.group(1)} is large (>{DEFAULT_MAX_LIMIT}); may be slow"
            )

        # crude cartesian-product heuristic: multiple disconnected MATCH nodes
        if upper.count("MATCH") >= 3 and "WHERE" not in upper and "-" not in q:
            warnings.append("Multiple unlinked MATCH clauses may form a cartesian product")

        return (len(issues) == 0), issues, warnings

    # ---- optional LLM review --------------------------------------------
    def _llm_review(self, q: str, result: VerificationResult) -> None:
        """Ask the LLM for a semantic sanity check. Never overrides a hard pass
        into a fail on parse errors — it only adds warnings / a rejection with a
        reason. Best-effort; failures are swallowed so the demo never crashes."""
        from .prompts import LLM_REVIEW_PROMPT
        try:
            msg = LLM_REVIEW_PROMPT.format(
                cypher_query=q,
                valid_node_labels=", ".join(sorted(self.valid_labels)),
                valid_relationship_types=", ".join(sorted(self.valid_rels)),
            )
            resp = self.llm.invoke(msg)
            text = getattr(resp, "content", str(resp)).strip()
            import json
            if "```" in text:
                text = text.split("```")[1].replace("json", "", 1).strip()
            verdict = json.loads(text)
            if not verdict.get("approved", True):
                result.approved = False
                result.issues.extend(verdict.get("issues", ["LLM review rejected the query"]))
            result.warnings.extend(verdict.get("warnings", []))
            result.reasoning += f" | LLM: {verdict.get('reasoning', '')}"
        except Exception as exc:  # pragma: no cover - best effort
            result.warnings.append(f"LLM review skipped ({exc})")


def verify_cypher_query(cypher_query: str, llm: Any = None) -> VerificationResult:
    """Convenience one-shot verification."""
    return CypherVerifier(llm=llm).verify(cypher_query)
