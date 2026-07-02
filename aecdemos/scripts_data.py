"""Download open datasets for the demos.

All sources are either US-government public domain or permissively licensed
(verified reachable during research). Nothing here uses ex-employer data.
"""
from __future__ import annotations

from pathlib import Path

import requests

from .config import DATA_DIR, DOCS_DIR

IFC_DIR = Path(DATA_DIR) / "ifc"

# The only RAG doc is Concrete.pdf (CSA A23.3), which is copyrighted and
# cannot be auto-downloaded. Place it manually in data/docs/ for local use.
DOC_SOURCES = {}

# Open IFC sample models (buildingSMART Duplex + Revit structural).
IFC_SOURCES = {
    "Duplex_Architecture.ifc":
        "https://raw.githubusercontent.com/youshengCode/IfcSampleFiles/master/Ifc2x3_Duplex_Architecture.ifc",
    "Revit_Structural.ifc":
        "https://raw.githubusercontent.com/youshengCode/IfcSampleFiles/master/Ifc4_Revit_STR.ifc",
}


def _download(url: str, dest: Path, console=None) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        if console:
            console.print(f"[dim]exists, skipping: {dest.name}[/dim]")
        return True
    try:
        with requests.get(url, stream=True, timeout=60,
                          headers={"User-Agent": "aecdemos/0.1"}) as r:
            r.raise_for_status()
            with dest.open("wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 16):
                    f.write(chunk)
        if console:
            console.print(f"[green]✓[/green] {dest.name} ({dest.stat().st_size // 1024} KB)")
        return True
    except Exception as exc:
        if console:
            console.print(f"[red]✗ {dest.name}: {exc}[/red]")
        return False


def download_docs(console=None):
    for name, url in DOC_SOURCES.items():
        _download(url, Path(DOCS_DIR) / name, console)
    if console:
        console.print(
            "[yellow]Note:[/yellow] Concrete.pdf (CSA A23.3) is copyrighted and cannot be "
            f"auto-downloaded. Place it manually at [cyan]{DOCS_DIR}/Concrete.pdf[/cyan] "
            "(local use only).\n"
            f"Docs in: [cyan]{DOCS_DIR}[/cyan]  →  next: [bold]rag ingest[/bold]"
        )


def download_ifc(console=None):
    for name, url in IFC_SOURCES.items():
        _download(url, IFC_DIR / name, console)
    if console:
        console.print(
            f"IFC models in: [cyan]{IFC_DIR}[/cyan]  →  next: "
            f"[bold]graph load --ifc {IFC_DIR}/Revit_Structural.ifc[/bold] "
            f"(needs: pip install ifcopenshell)"
        )
