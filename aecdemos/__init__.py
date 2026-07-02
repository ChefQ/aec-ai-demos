"""AEC AI Demos — standalone showcases of AI applied to structural/civil engineering.

Four composable pieces, all CLI-driven and LangSmith-traced:
  1. Text-to-Cypher over a BIM knowledge graph  (aecdemos.graphdb)
  2. BIM -> graph loader                         (aecdemos.graphdb.loader)
  3. LLM query guardrail                          (aecdemos.guardrail)
  4. RAG-with-citations + eval                    (aecdemos.rag)
  5. Router tying graph vs RAG together           (aecdemos.router)
"""

__version__ = "0.1.0"
