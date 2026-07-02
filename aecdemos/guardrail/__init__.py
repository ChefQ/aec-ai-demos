"""LLM query guardrail — safe execution of LLM-generated Cypher.

Ported and generalized from the Sidian AI `CypherVerifier`. Every generated
query passes 5 independent checks before it is allowed to touch the database:

    1. Safety        — reject write / mutating operations
    2. Schema        — referenced node labels & rel types must exist
    3. Syntax        — MATCH/RETURN structure, balanced brackets
    4. Engine-compat — strip Neo4j-only constructs unsupported by LadybugDB
    5. Complexity    — block pathologically expensive queries

All five run WITHOUT any API key (deterministic rule-based). An optional
LLM pass can be layered on top when an Anthropic key is configured.
"""
from .cypher_verifier import (
    CypherVerifier,
    VerificationResult,
    verify_cypher_query,
    VALID_NODE_LABELS,
    VALID_RELATIONSHIP_TYPES,
)

__all__ = [
    "CypherVerifier",
    "VerificationResult",
    "verify_cypher_query",
    "VALID_NODE_LABELS",
    "VALID_RELATIONSHIP_TYPES",
]
