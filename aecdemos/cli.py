"""aecdemos — CLI for the AEC AI demos.

Run `python -m aecdemos.cli --help` for the full command list. Every LLM/graph
invocation is traced to LangSmith when LANGSMITH_API_KEY is set.
"""
from __future__ import annotations

import json
import logging

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .tracing import enable_tracing

logging.basicConfig(level=logging.WARNING)
console = Console()

app = typer.Typer(add_completion=False, help="AI demos for structural/civil engineering (BIM graph + RAG).")
graph_app = typer.Typer(help="BIM knowledge graph: load + text-to-Cypher.")
rag_app = typer.Typer(help="RAG over engineering documents.")
data_app = typer.Typer(help="Download open datasets.")
app.add_typer(graph_app, name="graph")
app.add_typer(rag_app, name="rag")
app.add_typer(data_app, name="data")


@app.callback()
def _startup():
    if enable_tracing():
        console.print("[dim]LangSmith tracing: ON[/dim]")


# =========================================================================
# info
# =========================================================================
@app.command()
def info():
    """Show environment + database status."""
    from .config import have_llm, SYNTH_MODEL, FAST_MODEL, PROVIDER
    import os

    t = Table(title="aecdemos status", show_header=False)
    t.add_row("LLM provider", PROVIDER)
    t.add_row(f"{PROVIDER} key", "✅ set" if have_llm() else "❌ missing (LLM steps disabled)")
    t.add_row("LangSmith key", "✅ set" if (os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY")) else "❌ missing (no tracing)")
    t.add_row("Synth model", SYNTH_MODEL)
    t.add_row("Fast model", FAST_MODEL)
    try:
        from .graphdb.ladybug_client import get_ladybug_manager
        counts = get_ladybug_manager().counts()
        nonzero = {k: v for k, v in counts.items() if v}
        t.add_row("BIM graph", str(nonzero) if nonzero else "empty (run: graph load)")
    except Exception as e:
        t.add_row("BIM graph", f"error: {e}")
    try:
        from .rag.store import get_collection
        t.add_row("RAG chunks", str(get_collection().count()))
    except Exception as e:
        t.add_row("RAG chunks", f"error: {e}")
    console.print(t)


# =========================================================================
# graph
# =========================================================================
@graph_app.command("load")
def graph_load(
    ifc: str = typer.Option(None, help="Path to an IFC file to ingest (real open BIM data)."),
    storeys: int = typer.Option(6, help="Number of storeys for the synthetic model."),
    seed: int = typer.Option(42, help="Random seed for the synthetic model."),
):
    """Load the BIM graph — synthetic by default, or from an IFC file."""
    from .graphdb.loader import load_synthetic, load_ifc
    if ifc:
        console.print(f"Ingesting IFC: [cyan]{ifc}[/cyan] …")
        counts = load_ifc(ifc)
    else:
        console.print(f"Generating synthetic building ({storeys} storeys, seed {seed}) …")
        counts = load_synthetic(n_storeys=storeys, seed=seed)
    console.print(Panel(json.dumps(counts, indent=2), title="Loaded elements", border_style="green"))


def _require_key() -> bool:
    from .config import have_llm
    if not have_llm():
        console.print("[red]This step needs ANTHROPIC_API_KEY.[/red] "
                      "Copy .env.example to .env and add your key. "
                      "(The guardrail, graph loader, and retrieval eval run without a key.)")
        return False
    return True


@graph_app.command("query")
def graph_query(question: str, show_cypher: bool = True):
    """Ask a natural-language question against the BIM graph."""
    if not _require_key():
        raise typer.Exit(1)
    from .graphdb.subgraph import build_graph_subgraph
    res = build_graph_subgraph().invoke({"query": question})
    if show_cypher and res.get("cypher_query"):
        console.print(Panel(res["cypher_query"], title="Generated Cypher", border_style="magenta"))
    _print_verification(res.get("verification"))
    if res.get("error"):
        console.print(f"[red]{res['error']}[/red]")
    rows, cols = res.get("rows", []), res.get("columns", [])
    if rows:
        tbl = Table(*[str(c) for c in cols])
        for r in rows[:25]:
            tbl.add_row(*[str(x) for x in r])
        console.print(tbl)
    console.print(f"[dim]{res.get('row_count', 0)} rows[/dim]")


# =========================================================================
# guardrail
# =========================================================================
@app.command()
def guardrail(cypher: str):
    """Run the 5-check guardrail against a raw Cypher query."""
    from .guardrail import verify_cypher_query
    r = verify_cypher_query(cypher)
    _print_verification(r.to_dict())
    if r.issues:
        console.print(Panel("\n".join(r.issues), title="Blocking issues", border_style="red"))
    if r.warnings:
        console.print(Panel("\n".join(r.warnings), title="Warnings", border_style="yellow"))
    verdict = "[green]APPROVED[/green]" if r.approved else "[red]BLOCKED[/red]"
    console.print(f"Verdict: {verdict}")


def _print_verification(v: dict | None):
    if not v:
        return
    checks = [("Safety", "safety_passed"), ("Schema", "schema_passed"),
              ("Syntax", "syntax_passed"), ("Engine-compat", "engine_compatibility_passed"),
              ("Complexity", "complexity_passed")]
    t = Table(title="Guardrail (5 checks)")
    t.add_column("Check")
    t.add_column("Result")
    for name, key in checks:
        ok = v.get(key, True)
        t.add_row(name, "[green]pass[/green]" if ok else "[red]FAIL[/red]")
    console.print(t)


# =========================================================================
# rag
# =========================================================================
@rag_app.command("ingest")
def rag_ingest():
    """Chunk + embed all PDFs under data/docs/ into Chroma."""
    from .rag.ingest import ingest
    stats = ingest()
    console.print(Panel(json.dumps(stats, indent=2), title="Ingested", border_style="green"))


@rag_app.command("build-tree")
def rag_build_tree(rebuild: bool = typer.Option(False, help="Force a fresh build, ignoring the cache.")):
    """Build the structure-aware tree index (bookmarks + LLM summaries)."""
    if not _require_key():
        raise typer.Exit(1)
    from .config import DOCS_DIR
    from .rag.tree_builder import build_tree
    tree = build_tree(DOCS_DIR / "Concrete.pdf", rebuild=rebuild)
    nodes = tree["nodes"]
    total = len(nodes)
    branches = sum(1 for n in nodes.values() if not n["is_leaf"])
    leaves = total - branches
    summarized = sum(1 for n in nodes.values() if n.get("summary"))
    t = Table(title=f"Tree index — {tree['doc']}", show_header=False)
    t.add_row("Total nodes", str(total))
    t.add_row("Branches", str(branches))
    t.add_row("Leaves", str(leaves))
    t.add_row("Summaries generated", str(summarized))
    console.print(t)


@rag_app.command("ask")
def rag_ask(
    question: str,
    retriever: str = typer.Option("tree", help="tree|naive"),
    strategy: str = typer.Option("beam", help="greedy|beam (tree retriever only)"),
    k: int = 5,
):
    """Answer a question from the document corpus, with citations."""
    if not _require_key():
        raise typer.Exit(1)
    from .rag.subgraph import build_retrieval_subgraph
    kwargs = {"strategy": strategy} if retriever == "tree" else {}
    res = build_retrieval_subgraph(retriever, **kwargs).invoke({"query": question, "k": k})
    for p in res.get("passages", []):
        score = p.get("score")
        suffix = f"  (score={score})" if score is not None else ""
        console.print(f"[dim]{p['cite']}{suffix}[/dim]")
    console.print(Panel(res.get("answer", "(no answer)"), title="Answer", border_style="cyan"))


@rag_app.command("feedback")
def rag_feedback(question: str, answer: str, rating: str = typer.Argument(..., help="up|down")):
    """Record a thumbs up/down for an answer."""
    from .rag.feedback import record_feedback, feedback_summary
    record_feedback(question, answer, rating)
    console.print(f"Recorded. Summary: {feedback_summary()}")


# =========================================================================
# ask (router)
# =========================================================================
@app.command()
def ask(question: str):
    """Route a question to the BIM graph and/or RAG, then synthesize an answer."""
    from .router import build_router
    res = build_router().invoke({"query": question})
    console.print(f"[dim]route: {res.get('route')}[/dim]")
    if res.get("graph_cypher"):
        console.print(Panel(res["graph_cypher"], title="BIM Cypher", border_style="magenta"))
    console.print(Panel(res.get("answer", "(no answer)"), title="Answer", border_style="cyan"))


# =========================================================================
# comply
# =========================================================================
@app.command()
def comply(question: str):
    """Check whether a column satisfies CSA A23.3 minimum-reinforcement (§10.9.1)."""
    if not _require_key():
        raise typer.Exit(1)
    from .compliance.subgraph import build_compliance_subgraph
    res = build_compliance_subgraph().invoke({"query": question})

    if res.get("error"):
        console.print(f"[red]{res['error']}[/red]")
        return

    element = res.get("element") or {}
    check = res.get("check") or {}

    t = Table(title="Column facts", show_header=True)
    t.add_column("name")
    t.add_column("tag")
    t.add_column("section (W x D mm)")
    t.add_column("A_g mm^2")
    t.add_column("bars")
    t.add_column("A_st mm^2")
    t.add_column("rho %")
    diameters = element.get("diameters") or []
    t.add_row(
        str(element.get("name")),
        str(element.get("tag")),
        f"{element.get('width_mm')} x {element.get('depth_mm')}",
        str(check.get("gross_area_mm2")),
        f"{len(diameters)} @ {diameters[0] if diameters else 0.0} mm",
        str(check.get("steel_area_mm2")),
        str(check.get("ratio_pct")),
    )
    console.print(t)

    passes = check.get("passes")
    title = "PASS" if passes else "FAIL"
    border_style = "green" if passes else "red"
    console.print(Panel(res.get("answer", "(no answer)"), title=title, border_style=border_style))

    passages = res.get("clause_passages") or []
    cite = passages[0]["cite"] if passages else "CSA A23.3-14 §10.9.1"
    console.print(f"[dim]{cite}[/dim]")


# =========================================================================
# eval
# =========================================================================
@app.command("eval")
def eval_cmd(dataset: str = "curated", k: int = 5, answers: bool = False,
             compare: bool = typer.Option(False, help="Run naive vs tree retrieval side-by-side.")):
    """Evaluate RAG retrieval (and optionally answers) on a QA set."""
    if compare:
        if not _require_key():
            raise typer.Exit(1)
        from .eval.rag_eval import run_compare
        report = run_compare(dataset=dataset, k=k)

        agg = Table(title=f"RAG eval --compare — {report['dataset']} (n={report['n']}, k={report['k']})")
        agg.add_column("retriever")
        agg.add_column("keyword_recall")
        agg.add_column("clause_hit@k")
        agg.add_column("top1_clause_precision")
        for r in report["retrievers"]:
            agg.add_row(
                r["retriever"],
                str(r["keyword_recall"]),
                str(r["clause_hit@k"]),
                str(r["top1_clause_precision"]),
            )
        console.print(agg)

        t = Table(title="Per-question keyword hits")
        t.add_column("Question")
        for r in report["retrievers"]:
            t.add_column(r["retriever"])
        for i, item_row in enumerate(report["retrievers"][0]["rows"]):
            marks = []
            for r in report["retrievers"]:
                hit = r["rows"][i]["keyword_hit"]
                marks.append("[green]✓[/green]" if hit else "[red]✗[/red]")
            t.add_row(item_row["question"], *marks)
        console.print(t)
        return

    from .eval.rag_eval import run_eval
    report = run_eval(dataset=dataset, k=k, with_answers=answers)
    t = Table(title=f"RAG eval — {report['dataset']} (n={report['n']})", show_header=False)
    t.add_row("retrieval_recall", str(report["retrieval_recall"]))
    t.add_row("answer_coverage", str(report["answer_coverage"]))
    t.add_row("mean_latency_ms", str(report["mean_latency_ms"]))
    console.print(t)
    for r in report["results"]:
        mark = "[green]✓[/green]" if r["retrieval_hit"] else "[red]✗[/red]"
        console.print(f"{mark} {r['question']}")
        console.print(f"   [dim]{'; '.join(r['top_sources'])}[/dim]")


# =========================================================================
# data downloads
# =========================================================================
@data_app.command("docs")
def data_docs():
    """Download a few public-domain engineering PDFs into data/docs/."""
    from .scripts_data import download_docs
    download_docs(console)


@data_app.command("ifc")
def data_ifc():
    """Download open IFC sample models into data/ifc/."""
    from .scripts_data import download_ifc
    download_ifc(console)


if __name__ == "__main__":
    app()
