"""Prompts for tree-index navigation.

The answer-synthesis step reuses aecdemos.rag.prompts (RAG_ANSWER_PROMPT /
format_context) so answer formatting stays identical across retrievers.
"""

NAVIGATE_PROMPT = """You are navigating the table-of-contents tree of a structural
design code to find the node(s) that answer the user's question. You act like an
engineer who reasons over the document's own structure, rather than searching by
keyword similarity.

You are shown a list of CANDIDATE nodes at the current level. Each line has the
form `- <id> | clause=<clause number or -> | title='...': <summary or text
snippet>`. The id is the bare token at the start of the line (e.g. "n45") — use
EXACTLY that token, with no prefix or label, when referencing a candidate.

Question:
{question}

Candidate nodes:
{candidates}

Decide, for each candidate:
  - "stop_here": this candidate's content ALREADY contains the answer — include
    its id here so we return its full text.
  - "descend": this candidate is a branch whose subtree LIKELY contains the
    answer, but you need to open it and look at its children to know exactly
    where — include its id here (up to 2 ids).

Prefer "stop_here" when a candidate clearly is the answer. Prefer "descend" to
open a promising branch. Both lists may be empty if no candidate is relevant.

Respond with ONLY JSON in this exact shape, no markdown fences, no commentary:
{{"descend": ["id", ...], "stop_here": ["id", ...], "reasoning": "one line"}}
"""

NAVIGATE_BEAM_PROMPT = """You are navigating the table-of-contents tree of a structural
design code to find the node(s) that answer the user's question. You act like an
engineer who reasons over the document's own structure, rather than searching by
keyword similarity.

You are shown a list of CANDIDATE nodes at the current level, which may span
SEVERAL different branches of the tree. Each line has the form `- <id> |
clause=<clause number or -> | title='...': <summary or text snippet>`. The id
is the bare token at the start of the line (e.g. "n45") — use EXACTLY that
token, with no prefix or label, when referencing a candidate.

Question:
{question}

Candidate nodes:
{candidates}

Keep a BEAM of up to {beam} candidates alive for further exploration — do not
commit to a single branch too early. A promising sibling can look weaker than
another branch at first glance but still hold the answer, so prefer keeping
several plausible branches over greedily picking just one.

Decide:
  - "keep": up to {beam} candidate ids whose subtree is still worth exploring
    (may span different branches).
  - "answer": candidate ids whose content ALREADY contains the answer.

Both lists may be empty if no candidate is relevant.

Respond with ONLY JSON in this exact shape, no markdown fences, no commentary:
{{"keep": ["id", ...], "answer": ["id", ...], "reasoning": "one line"}}
"""
