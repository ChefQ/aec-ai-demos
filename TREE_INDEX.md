# Tree-Index Retrieval — a deep dive

This explains the flagship retriever: **reasoning-based tree navigation** over a
document, versus the **naive flat-vector RAG** it is contrasted against. It also
answers the specific question: *when a node is "summarized," what exactly is being
summarized* — and why summarizing leaf clauses is redundant.

Grounded in the real target document, **CSA A23.3-14 "Design of Concrete
Structures"** (`data/docs/Concrete.pdf`, 297 pages). Its PDF bookmarks give us a
**521-node tree**: 32 sections, 167 subsections, 322 leaf sub-clauses.

---

## 1. Naive RAG throws away structure

Today's pipeline flattens the PDF into fixed-size chunks and picks the top-k by
cosine similarity:

```
        PDF ──chop──►  [chunk1][chunk2][chunk3] ... [chunkN]     (1,100 chars each)
                            │      │      │             │
                          embed  embed  embed         embed      (one vector each)
                            ▼      ▼      ▼             ▼
   question ─embed─►  ● ─ nearest-neighbour search ─► top 5 chunks
```

A chunk boundary falls wherever 1,100 characters happen to land — mid-clause,
mid-table, mid-formula. The document's *organization* (Section → Subsection →
Clause) is discarded. For a code that is nothing but organized, cross-referenced
clauses, that's throwing away the most useful signal.

---

## 2. The document is already a tree

CSA A23.3's own table of contents **is** a tree. A slice of it:

```
10  Columns                                     ← section        (depth 0)
├── 10.9  Reinforcement limits                  ← subsection     (depth 1)
│   ├── 10.9.1  Area of longitudinal reinf.     ← leaf clause    (depth 2)
│   ├── 10.9.2  Minimum number of bars          ← leaf clause
│   └── 10.9.3  Bar spacing                      ← leaf clause
└── 10.10 Ties
    ├── 10.10.1 ...
    └── 10.10.2 ...
```

We reconstruct this tree directly from the PDF bookmarks (reliable, no guessing).

---

## 3. Anatomy of a node

Every node in the tree carries three things:

```
┌───────────────────────────────────────────────────────────────┐
│ NODE  10.9  "Reinforcement limits"                              │
│───────────────────────────────────────────────────────────────│
│ title   : "10.9 Reinforcement limits"                          │
│ text    : the actual wording found under this heading           │  ← RETURNED + CITED
│ summary : a 1-line description of what's under this node         │  ← used to NAVIGATE
│ pages   : 142–144      children: [10.9.1, 10.9.2, 10.9.3]        │
└───────────────────────────────────────────────────────────────┘
```

- **text** = the real clause wording. This is what we ultimately return to the
  LLM and what we cite ("§10.9.1"). Kept on every node.
- **summary** = a short LLM-written description of *what you'll find under this
  node*. The navigation agent reads summaries to decide **which branch to enter**
  without reading everything. Costs one (cheap) LLM call per node at index time.

---

## 4. Retrieval = navigation, not similarity

Instead of nearest-neighbour over fragments, an LLM agent walks the tree like an
engineer using the table of contents:

```
  NAIVE (flat vector)                 TREE (navigation)
  ───────────────────                 ─────────────────
  question                            question
     │ embed                             │
     ▼                                   ▼  read 32 section summaries
  cosine top-k  ─►  5 stray chunks    "10 Columns"  ─► looks right, enter
                                         │
                                         ▼  read 10's subsection summaries
                                      "10.9 Reinforcement limits" ─► enter
                                         │
                                         ▼  read the leaf clauses
                                      return 10.9.1 (+ cite §10.9.1)
```

The agent *reasons over structure* and lands on a precise, whole clause with an
exact citation — instead of hoping the right sentence was the most cosine-similar.

---

## 5. What exactly is being summarized? (the key question)

A node's **summary describes everything contained under that node** — its whole
subtree. That is the important part:

- A **branch** node (section/subsection) contains **many** child clauses. Its
  summary *compresses many clauses into one navigational sentence*. This is real
  information gain: the agent reads one line and knows whether the answer is
  inside, without reading all the children.

- A **leaf** node contains **one atomic clause**. "Summarizing" it just
  paraphrases that single sentence — the summary is ≈ the text. No compression,
  no navigational value added.

### Concrete comparison (illustrative wording)

**Branch `10.9 Reinforcement limits`** — its subtree is three clauses:

```
 text (subtree):
   10.9.1  "The area of longitudinal reinforcement shall be not less than
            0.01 and not more than 0.08 times the gross area Ag."
   10.9.2  "A minimum of four bars shall be used in rectangular columns and
            six in circular columns with spirals."
   10.9.3  "Clear spacing between longitudinal bars shall be at least ..."

 summary (what gets generated):
   "Limits on column longitudinal reinforcement: steel ratio 1%–8% of Ag,
    minimum bar counts, and clear bar spacing."
        ▲ compresses 3 clauses → 1 line the agent uses to decide 'go here'   ✅ useful
```

**Leaf `10.9.1`** — its content is a single rule:

```
 text:
   "The area of longitudinal reinforcement shall be not less than 0.01 and
    not more than 0.08 times the gross area Ag."

 summary (if we generated one):
   "Minimum 1% and maximum 8% longitudinal steel ratio for columns."
        ▲ basically the same sentence, no shorter, adds nothing              ✗ redundant
```

**So in both cases we summarize "a node's content."** The difference is *what the
content is*: for a branch it's a **bundle of clauses** (summary compresses); for a
leaf it's **one clause** (summary ≈ text). That's the whole point — summaries earn
their keep only where there are multiple children to abstract over.

---

## 6. Granularity: Option A vs Option B

The choice is **how deep we generate summaries** (text is always kept on all nodes).

Legend: `[S]` = has a generated summary · `[T]` = text only (no summary)

**Option A — summarize every node (all 521):**
```
[S] 10 Columns
 ├─[S] 10.9 Reinforcement limits
 │   ├─[S] 10.9.1 Area of longitudinal reinforcement   ← summary ≈ text (redundant)
 │   ├─[S] 10.9.2 Minimum number of bars               ← summary ≈ text (redundant)
 │   └─[S] 10.9.3 Bar spacing                           ← summary ≈ text (redundant)
 └─[S] 10.10 Ties
```

**Option B — summarize branches only (199: 32 sections + 167 subsections):**
```
[S] 10 Columns
 ├─[S] 10.9 Reinforcement limits
 │   ├─[T] 10.9.1 Area of longitudinal reinforcement   ← agent reads text directly
 │   ├─[T] 10.9.2 Minimum number of bars
 │   └─[T] 10.9.3 Bar spacing
 └─[S] 10.10 Ties
```

At the final hop, Option B has the agent read the **full text** of the handful of
leaf clauses under the chosen subsection (typically 2–5 short clauses) instead of
their summaries. Same outcome, and you skip summarizing 322 atomic clauses whose
summaries would just echo their text.

### Cost (one-time indexing, cheap model)

| | Summaries generated | Summarizes atomic leaves? |
|---|---|---|
| Option A | **521** | Yes → redundant work |
| **Option B (chosen)** | **199** | No → only branches |

Both are cheap (cents, one-time). Option B is chosen because it's **~60% of the
calls** *and* semantically cleaner — you only summarize where summarizing means
something.

---

## 7. Cost & models

- **Indexing (one-time):** build tree from bookmarks (free) + generate ~199 branch
  summaries **plus the handful of long leaves** (size-aware, §11a) with the
  **cheap** model (gpt-4o-mini). Cached to `tree.json`.
- **Query time:** navigation agent + answer synthesis on the **smart** model
  (gpt-4o) for the best navigation quality. *A production system could try the
  cheap model for navigation and benchmark the trade-off.*

---

## 8. How we build the tree (ingestion pipeline)

```mermaid
flowchart LR
    PDF["Concrete.pdf<br/>(CSA A23.3)"] --> OUT["read PDF bookmarks<br/>(pypdf outline)"]
    OUT --> TREE["build node tree<br/>{clause_no, title, level,<br/>page range, parent}"]
    TREE --> TXT["attach text<br/>(slice pages per node)"]
    TXT --> SUM["summarize branches + long leaves<br/>(size-aware, cheap model, ~200 nodes)"]
    SUM --> JSON[("tree.json<br/>(cached)")]
```

Reliable because the structure comes from the document's own bookmarks; the only
fallback needed for a bookmark-less doc is clause-number regex (CSA's numbering is
highly regular).

---

## 9. End-to-end example (the compliance use case)

Question: *"Does column C-12 meet CSA A23.3 minimum longitudinal reinforcement?"*

```
GRAPH branch   : C-12 → Ag (from section), Ast (from rebar), f'c        (facts)
TREE  branch   : navigate 10 Columns → 10.9 → 10.9.1                     (rule)
                 returns "ρ must be 1%–8% of Ag"  (cite §10.9.1)
SYNTHESIS      : ρ = Ast/Ag = 1.6%  →  1% ≤ 1.6% ≤ 8%  →  PASS [§10.9.1]
```

The tree retriever is what makes the *rule* half precise and citable — the naive
retriever would return assorted column-related fragments and might miss the exact
clause.

---

## 10. Summary

- Naive RAG = flat nearest-neighbour over fragments; ignores structure.
- Tree index = navigate the document's real hierarchy to a precise, citable clause.
- A **summary** abstracts a node's **subtree**; it only adds value where reading
  the raw content is expensive — i.e. **branches** (many children) **and long
  leaves**. See §11 for the size-aware refinement.
- Cheap model for one-time summaries; smart model for live navigation + synthesis.

---

## 11. Design Q&A (refinements from review)

### 11a. "Aren't some leaf clauses long, making their summary non-redundant?"
Yes. Measured on CSA A23.3's 434 leaf clauses (page-span ≈ length proxy):

| leaf length | count |
|---|---|
| ≤ 1 page (atomic) | 405 (93%) |
| 2–3 pages | 23 |
| 4+ pages (max **14**) | 6 |

So "summary ≈ text" holds for the ~93% short leaves, but **not** for the long
tail. **Refined rule (adopted): size-aware Option B** — always summarize
branches; **also** summarize any leaf whose text is long (> ~1 page / N tokens);
skip summaries only for short atomic leaves. Strictly better than pure
depth-based, at negligible extra cost.

### 11b. "Where are the embeddings? Is PageIndex really embedding-free?"
Correct — **PageIndex is "vectorless, reasoning-based RAG" by design**: no
embeddings, no chunking, no vector DB. At query time it hands the TOC tree
(titles + summaries) to the LLM and asks it to *reason* about which node holds the
answer (framed after AlphaGo: navigate with a strategy, not exhaustive/statistical
search). The document's structure + node summaries play the role that the
embedding index plays in vector RAG.

Embeddings are **complementary, not excluded** — in a scaled system you'd add them:

```
   (a) PREFILTER across many/large docs        (b) WITHIN a long leaf
   ─────────────────────────────────────       ────────────────────────
   query ─embed─► shortlist candidate nodes     14-page clause → chunk+embed
                     │                            → vector-search inside it
                     ▼                              for the exact passage
             LLM reasons over shortlist
```
   (c) HYBRID ranking: blend cosine similarity + LLM reasoning.

Tradeoff: pure reasoning-nav is structure-aware with clause-level citations but
uses more LLM calls/latency per query; vectors are cheap/fast but structure-blind.
For **this** demo (one 297-page doc, 32 top sections) pure reasoning is ideal and
gives the cleanest contrast vs the naive vector RAG; the hybrid is the natural
"next level."
