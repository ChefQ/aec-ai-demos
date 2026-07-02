"""Ingest engineering PDFs into the Chroma vector store.

Reads every PDF under data/docs/, splits each page into overlapping chunks, and
stores them with per-chunk metadata (source filename + page number) so every
retrieved passage can be cited precisely.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import List

from ..config import DOCS_DIR
from .store import get_collection, reset_collection

log = logging.getLogger("RAG_INGEST")

CHUNK_SIZE = 1100
CHUNK_OVERLAP = 150


def _chunk(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    text = " ".join(text.split())  # normalise whitespace
    if len(text) <= size:
        return [text] if text else []
    chunks, start = [], 0
    while start < len(text):
        end = start + size
        chunks.append(text[start:end])
        start = end - overlap
    return chunks


def _read_pdf_pages(path: Path):
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    for i, page in enumerate(reader.pages):
        try:
            yield i + 1, page.extract_text() or ""
        except Exception as exc:  # pragma: no cover
            log.warning("failed to read %s p.%d: %s", path.name, i + 1, exc)


def ingest(docs_dir: Path = None, reset: bool = True) -> dict:
    """Ingest all PDFs in docs_dir. Returns {files, chunks}."""
    docs_dir = Path(docs_dir or DOCS_DIR)
    pdfs = sorted(docs_dir.glob("*.pdf"))
    if not pdfs:
        raise FileNotFoundError(
            f"No PDFs found in {docs_dir}. Run: python -m aecdemos.cli data docs"
        )

    coll = reset_collection() if reset else get_collection()

    n_chunks = 0
    n_files = 0
    for pdf in pdfs:
        # Skip unreadable / truncated PDFs rather than failing the whole ingest.
        try:
            from pypdf import PdfReader
            PdfReader(str(pdf))
        except Exception as exc:
            log.warning("skipping unreadable PDF %s: %s", pdf.name, exc)
            continue
        n_files += 1
        ids, docs, metas = [], [], []
        for page_no, text in _read_pdf_pages(pdf):
            for j, chunk in enumerate(_chunk(text)):
                ids.append(f"{pdf.stem}-p{page_no}-c{j}")
                docs.append(chunk)
                metas.append({"source": pdf.name, "page": page_no, "chunk": j})
        # batch add per file
        for k in range(0, len(ids), 256):
            coll.add(ids=ids[k:k+256], documents=docs[k:k+256], metadatas=metas[k:k+256])
        n_chunks += len(ids)
        log.info("ingested %s: %d chunks", pdf.name, len(ids))

    return {"files": n_files, "chunks": n_chunks}
