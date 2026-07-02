"""Prompts for the RAG answer node."""

RAG_ANSWER_PROMPT = """You are a structural/civil engineering assistant. Answer the question
using ONLY the numbered context passages below. Cite every claim with its passage
number in square brackets, e.g. [1], [2]. If the passages do not contain the answer,
say so plainly — do not invent facts.

Question:
{question}

Context passages:
{context}

Write a concise, technically accurate answer with inline [n] citations, then a
"Sources:" list mapping each [n] to its document and page.
"""


def format_context(passages) -> str:
    blocks = []
    for i, p in enumerate(passages, 1):
        blocks.append(f"[{i}] (from {p['source']}, p.{p['page']})\n{p['content']}")
    return "\n\n".join(blocks)
