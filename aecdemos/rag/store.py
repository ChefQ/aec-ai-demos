"""Chroma vector store helper.

Uses Chroma's built-in local embedding model (all-MiniLM-L6-v2 via onnxruntime)
so retrieval needs NO API key and NO torch. The model is downloaded once on
first use.
"""
from __future__ import annotations

import chromadb

from ..config import CHROMA_DIR

COLLECTION_NAME = "eng_docs"


def get_client():
    return chromadb.PersistentClient(path=CHROMA_DIR)


def get_collection():
    """Return the engineering-docs collection (created if missing)."""
    return get_client().get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )


def reset_collection():
    client = get_client()
    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass
    return get_collection()
