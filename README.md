# AEC AI Demos — AI for Structural & Civil Engineering

Conversational AI **grounded in real building data and engineering codes** instead
of guessing. An engineer asks a plain-English question; the system decides whether
the answer lives in the **building model** (a graph database) or in the **design
code** (a document), retrieves it, and answers **with citations** — and it can
combine both to run an automated **code-compliance check**.

Everything runs from the **command line**, and every model/graph call is **traced
in [LangSmith](https://smith.langchain.com/)** so you can inspect the execution
tree. All data is **open or synthetic** — no proprietary data anywhere.

> ⚠️ **Not for real engineering use.** The compliance checks are a software
> demonstration on synthetic data. They are illustrative only and must never be
> relied upon for actual structural design or code conformance.

---

## What it does

- **BIM knowledge graph + natural-language → Cypher.** Ask questions about a
  building model; an LLM writes the Cypher, a deterministic **guardrail** vets it,
  and only then does it touch the database.
- **A safety guardrail for generated queries.** Five deterministic checks
  (safety / schema / syntax / engine-compatibility / complexity) block unsafe or
  invalid Cypher *before* it runs — no LLM, no network, unit-tested.
- **Document RAG two ways.** A **naive** flat-vector baseline vs. a structure-aware
  **tree-index** retriever that navigates the code's own table of contents to a
  precise, citable clause (see [TREE_INDEX.md](TREE_INDEX.md)).
- **Beam-search navigation** over the document tree (with a greedy variant kept for
  comparison).
- **An honest evaluation harness** comparing the retrievers on keyword recall and
  clause-level precision.
- **A compliance "both-route".** Combines graph facts (a column's geometry and
  rebar) with the governing code clause to compute a deterministic **PASS/FAIL**
  verdict — the LLM only *retrieves*; the verdict is pure arithmetic.
- **A router** that classifies each question and dispatches to graph / RAG / both /
  compliance.

---

## Architecture

```mermaid
flowchart TD
    U["Engineer (CLI)"] --> ROUTER

    subgraph ROUTER["Router (LangGraph)"]
        RT["classify:\ngraph / rag / both / compliance"]
    end

    RT -->|graph| GSUB
    RT -->|rag| RSUB
    RT -->|compliance| CSUB
    GSUB --> SY["synthesize / answer (+ citations)"]
    RSUB --> SY
    CSUB --> SY

    subgraph GSUB["BIM graph subgraph"]
        GEN["generate Cypher (LLM)"] --> VER["guardrail: 5 checks"]
        VER -->|approved| EXE["execute on LadybugDB"]
        VER -->|blocked| BLK["blocked — DB untouched"]
    end

    subgraph RSUB["RAG subgraph"]
        RET["retrieve\n(naive vector OR tree navigation)"] --> ANW["answer (LLM, cited)"]
    end

    subgraph CSUB["Compliance both-route"]
        FF["graph facts:\nA_g, A_st"] --> EVAL["evaluate\n(pure Python)"]
        FC["code clause:\ntree → §10.9"] --> EVAL
        EVAL --> VD["PASS / FAIL + citation"]
    end

    EXE --> DB[("LadybugDB\nembedded graph")]
    RET --> CH[("Chroma\nvector store")]
```

Each capability is its own package and follows the same three-file shape —
`prompts.py` (LLM text) · a pure-logic module (algorithm, offline, testable) ·
`subgraph.py` (thin LangGraph wrapper for tracing). Reasoning is kept separate
from side-effects: the guardrail and the compliance math have no LLM and no
database dependency.

---

## The BIM data model

An IFC-native, concrete-aware property graph:

```mermaid
erDiagram
    Project  ||--o{ Site      : HAS_SITE
    Site     ||--o{ Building  : HAS_BUILDING
    Building ||--o{ Storey    : HAS_STOREY
    Storey   ||--o{ Beam      : CONTAINS
    Storey   ||--o{ Column    : CONTAINS
    Storey   ||--o{ Slab      : CONTAINS
    Storey   ||--o{ Wall      : CONTAINS
    Storey   ||--o{ Footing   : CONTAINS
    Column   ||--o{ Material  : MADE_OF
    Column   ||--o{ Rebar     : REINFORCED_BY

    Column {
        string id PK
        string tag
        double width_mm
        double depth_mm
        double height_mm
    }
    Material {
        string category
        double compressive_strength_mpa
        double yield_strength_mpa
    }
    Rebar {
        double nominal_diameter_mm
        string steel_grade
    }
```

Structural elements (`Beam, Column, Slab, Wall, Footing`) are contained in a
`Storey`, are `MADE_OF` a `Material` (concrete `f'c` or steel `Fy`), and can be
`REINFORCED_BY` `Rebar`. The loader builds this either **synthetically**
(parametric, no external data) or from a **real open IFC model** via
`ifcopenshell`.

---

## Two retrievers: naive vs. tree

The naive baseline chops the PDF into fixed-size chunks and picks the top-k by
cosine similarity — discarding the document's structure. The **tree index**
reconstructs the code's own section/subsection/clause hierarchy from the PDF
bookmarks and lets an LLM *navigate* it, landing on a whole, citable clause. Full
explanation with diagrams in **[TREE_INDEX.md](TREE_INDEX.md)**.

### Benchmark (CSA A23.3 QA set, n=7, k=5)

| Retriever | keyword recall | clause hit@k | top-1 clause precision |
|---|---|---|---|
| naive (flat vector) | 1.00 | 0.14 | 0.00 |
| tree (greedy) | 0.86 | 0.57 | 0.57 |
| tree (beam) | 1.00 | **1.00** | 0.57 |

The same page→clause resolver is applied to *both* retrievers, so the comparison
is symmetric. Keyword recall rewards breadth (the naive retriever returns five
whole pages); the clause-level metric shows the tree retriever surfaces the
*correct clause* far more reliably. Reproduce with `eval --compare`.

---

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add one LLM key (OpenAI / Anthropic / Gemini) + optional LangSmith
python -m aecdemos.cli info # sanity check
```

**What needs an API key:** the guardrail, the graph loader, and the retrieval-recall
eval run with **no key**. Cypher generation, RAG answers, tree navigation, the
compliance check, and the router need one LLM provider key.

### The compliance document (bring your own)

The retrieval and compliance demos target a concrete design code. The reference
document used in development — **CSA A23.3 "Design of Concrete Structures"** — is
copyrighted and is **not** distributed with this repository.

To run these demos, **place a design/compliance PDF you are licensed to use at
`data/docs/Concrete.pdf`**, then run `rag build-tree` (and `rag ingest` for the
naive retriever). The `data/` folder ships with an empty skeleton (`data/docs/`,
`data/ifc/`); its contents are gitignored.

Not sure which document to use, or want guidance on setting one up? Reach out:
**seunqcardoso@gmail.com**.

---

## Usage

```bash
# Build the synthetic building (no key)
python -m aecdemos.cli graph load --storeys 3

# Guardrail — block unsafe/invalid Cypher (no key)
python -m aecdemos.cli guardrail "MATCH (c:\`Column\`) DETACH DELETE c"   # BLOCKED: safety
python -m aecdemos.cli guardrail "MATCH (g:Gremlin) RETURN g"            # BLOCKED: schema
python -m aecdemos.cli guardrail "MATCH (c:\`Column\`) RETURN count(c)"    # APPROVED

# Ask the building model (LLM)
python -m aecdemos.cli graph query "How many columns are on Level 2?"

# RAG with citations — tree navigation (needs corpus + key)
python -m aecdemos.cli rag build-tree
python -m aecdemos.cli rag ask "What is the minimum longitudinal reinforcement for a column?" --strategy beam

# Compare retrievers (needs corpus + key)
python -m aecdemos.cli eval --compare

# Compliance both-route (needs corpus + key)
python -m aecdemos.cli comply "Does column C200 comply with minimum reinforcement?"

# Router — decides where the answer lives (LLM)
python -m aecdemos.cli ask "How many columns are on Level 2?"
```

A step-by-step tour is in **[WALKTHROUGH.md](WALKTHROUGH.md)**. Every `graph query`,
`rag ask`, `comply`, and `ask` emits a LangSmith trace when `LANGSMITH_API_KEY`
is set.

### Real open BIM data (IFC)

```bash
pip install ifcopenshell
python -m aecdemos.cli data ifc      # download an open IFC sample
python -m aecdemos.cli graph load --ifc data/ifc/Revit_Structural.ifc
```

---

## Repo layout

```
aecdemos/
  config.py            # provider/model selection, key handling
  tracing.py           # LangSmith on/off
  guardrail/           # the 5-check Cypher verifier (pure, tested)
  graphdb/             # LadybugDB client, schema, loader, text-to-Cypher
  rag/                 # ingest + naive retriever AND tree builder/retriever
  compliance/          # deterministic §10.9 checks + the both-route subgraph
  router/              # classify -> graph / rag / both / compliance
  eval/                # retrieval + clause-precision evaluation
  cli.py               # single entry point
tests/                 # offline unit tests (guardrail, tree, compliance)
data/                  # gitignored: docs/, ifc/, tree/, DB, vector store
```

---

## Tech stack

| Concern | Choice | Why |
|---|---|---|
| Graph database | **LadybugDB** (embedded) | Maintained MIT fork of Kùzu; Cypher dialect, no server. |
| Orchestration | **LangGraph** | Explicit node/edge graphs → clean traces. |
| LLM | **OpenAI / Anthropic / Gemini** (configurable) | Swappable provider in `config.py`. |
| Vector store | **Chroma** + built-in local embeddings | No embedding API key, no PyTorch. |
| PDF / IFC | **pypdf** / **ifcopenshell** | Dependency-light document + BIM parsing. |
| CLI | **Typer + Rich** | Readable tables/panels in the terminal. |
| Tracing | **LangSmith** | Inspect each run's decision tree. |

---

## Data & licensing

- **Building model:** synthetic parametric structure (no external data), or an
  open buildingSMART / sample IFC model loaded via `ifcopenshell`.
- **Design code:** not included — supply your own licensed PDF (see *Setup*).
- The code in this repository is provided for educational and demonstration
  purposes. See the disclaimer at the top: it is **not** a substitute for
  professional structural engineering or code-conformance review.
