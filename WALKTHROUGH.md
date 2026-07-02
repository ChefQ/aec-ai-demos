# Walkthrough — a guided tour

Six self-contained paths, each exercising a different part of the system. Paths 1–2
need no API key; the rest need one LLM provider key (and the retrieval paths need a
document corpus — see the README's *Setup* section).

**Common setup (once per terminal):**
```bash
source .venv/bin/activate
export PYTHONPATH=.
```

---

## Loading the data (do this once per machine)

The demos use three data sources; `data/` is gitignored, so on a fresh machine set
them up like this:

```bash
# A. Synthetic BIM graph — no external file needed
python -m aecdemos.cli graph load --storeys 3

# B. Real open IFC model — freely downloadable, then load into the graph
python -m aecdemos.cli data ifc                                       # downloads to data/ifc/
python -m aecdemos.cli graph load --ifc data/ifc/Revit_Structural.ifc

# C. Document corpus (for RAG/compliance) — supply your own licensed PDF.
#    It is NOT auto-downloaded (the reference code, CSA A23.3, is copyrighted).
mkdir -p data/docs && cp /path/to/Concrete.pdf data/docs/Concrete.pdf
python -m aecdemos.cli rag build-tree     # tree index (for the tree retriever)
python -m aecdemos.cli rag ingest         # Chroma vectors (for the naive retriever)
```

`graph load` is either/or: `--storeys N` builds the synthetic model, `--ifc PATH`
loads a real one — both populate the same schema. Re-running wipes and rebuilds.

---

## Path 1 — Smoke test: "is everything wired?" (no key)
```bash
python -m aecdemos.cli info                     # provider, keys, graph counts, RAG chunks
pytest -q                                       # offline unit tests should pass
python -m aecdemos.cli graph load --storeys 3   # (re)build the synthetic building
```
**Look for:** `info` shows your provider/keys and element counts; tests pass; the
loader reports Column / Beam / Slab / Wall / Footing / Rebar counts.

---

## Path 2 — The guardrail: safe generated queries (no key)
Show each of the 5 checks catching a bad query, then one that passes.
```bash
python -m aecdemos.cli guardrail "MATCH (c:\`Column\`) DETACH DELETE c"                 # Safety
python -m aecdemos.cli guardrail "MATCH (g:Gremlin) RETURN g"                          # Schema
python -m aecdemos.cli guardrail "MATCH (c:\`Column\`) WHERE c.height_mm > 3000"         # Syntax (no RETURN)
python -m aecdemos.cli guardrail "MATCH (n:\`Column\`) CALL apoc.path.expand(n) RETURN n" # Engine-compat
python -m aecdemos.cli guardrail "MATCH (a)-[*1..50]->(b) RETURN a LIMIT 5"            # Complexity
python -m aecdemos.cli guardrail "MATCH (c:\`Column\`) RETURN count(c)"                  # APPROVED
```
**Look for:** exactly one check flips to `FAIL` per bad query (with a reason); the
last is all-green `APPROVED`. `Column` is a reserved word, so it is written with
backticks.

---

## Path 3 — Text-to-Cypher over the BIM graph (needs key)
Plain-English questions → generated Cypher → guardrail verdict → real results.
```bash
python -m aecdemos.cli graph query "How many columns are on Level 2?"
python -m aecdemos.cli graph query "List each material and its compressive strength"
python -m aecdemos.cli graph query "How many footings are in the building?"
python -m aecdemos.cli graph query "Which storey has the most beams?"
```
**Look for:** the "Generated Cypher" panel, an all-green guardrail table, then a
result table.

---

## Path 4 — RAG with citations: naive vs. tree (needs corpus + key)
Build the tree index once, then contrast the two retrievers on the same question.
```bash
python -m aecdemos.cli rag build-tree
python -m aecdemos.cli rag ask "What is the minimum longitudinal reinforcement for a column?" --retriever naive
python -m aecdemos.cli rag ask "What is the minimum longitudinal reinforcement for a column?" --retriever tree --strategy greedy
python -m aecdemos.cli rag ask "What is the minimum longitudinal reinforcement for a column?" --retriever tree --strategy beam
```
**Look for:** the naive retriever returns several page-level chunks; the tree
retriever returns a specific clause with a `§`-citation. On this question the greedy
tree descent picks the wrong top-level branch, while beam search recovers and lands
the correct clause.

---

## Path 5 — Evaluate the retrievers (needs corpus + key)
```bash
python -m aecdemos.cli eval --compare
```
**Look for:** a table comparing naive / tree-greedy / tree-beam on keyword recall,
clause-hit@k, and top-1 clause precision.

---

## Path 6 — Compliance both-route + router + LangSmith (needs corpus + key)
Combine graph facts and the code clause into a deterministic PASS/FAIL verdict.
```bash
python -m aecdemos.cli comply "Does column C200 comply with minimum reinforcement?"   # PASS
python -m aecdemos.cli comply "Does column C203 comply with minimum reinforcement?"   # FAIL
python -m aecdemos.cli ask "Does column C203 comply with minimum reinforcement?"      # router -> compliance
python -m aecdemos.cli ask "How many columns are on Level 2?"                         # router -> graph
```
**Look for:** a facts table (section, A_g, bars, A_st, ρ), a green **PASS** / red
**FAIL** panel, and the governing clause citation. With `LANGSMITH_API_KEY` set,
open the project in LangSmith and expand the latest trace to see the branches nested
inside.

---

### Tips
- **Reset the graph** anytime with `graph load` (wipes + rebuilds). Vary
  `--storeys` / `--seed`.
- The document corpus is **not shipped** (copyright) — place a licensed PDF at
  `data/docs/Concrete.pdf` first (see README *Setup*).
