"""Vector store indexer.

Backends
--------
FAISS (local dev)
    - IndexFlatIP on Titan-normalised vectors (dot product == cosine similarity)
    - Saves two files: ``<faiss_index_path>.faiss`` and ``<faiss_index_path>.pkl``
    - The .pkl file stores enriched metadata for every vector

Amazon OpenSearch Serverless (production)
    - Creates the k-NN index with the correct mapping if it doesn't exist
    - Bulk-indexes documents with their embedding vectors
    - Uses AWS SigV4 authentication via requests-aws4auth

Both backends emit an IndexStats object with counts and timing.
"""

from __future__ import annotations

import pickle
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.config import settings
from app.ingestion.chunker import Chunk
from app.utils.logger import get_logger

logger = get_logger(__name__)

_EMBED_BATCH_SIZE = 32          # embed this many chunks per API call loop
_OS_BULK_BATCH_SIZE = 100       # OpenSearch bulk batch size


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

@dataclass
class IndexStats:
    backend: str
    total_chunks: int
    vectors_written: int
    elapsed_seconds: float
    index_path: str
    errors: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        lines = [
            f"  Backend        : {self.backend}",
            f"  Chunks indexed : {self.vectors_written} / {self.total_chunks}",
            f"  Time taken     : {self.elapsed_seconds:.1f}s",
            f"  Index location : {self.index_path}",
        ]
        if self.errors:
            lines.append(f"  Errors         : {len(self.errors)}")
            for e in self.errors[:3]:
                lines.append(f"    • {e}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Embedding helper
# ---------------------------------------------------------------------------

def _embed_chunks(
    chunks: list[Chunk],
    progress_callback=None,
) -> list[list[float]]:
    """
    Embed all chunks using TitanEmbedder, processing in batches.

    ``progress_callback(n)`` is called after every batch of n embeddings
    (used by tqdm in the ingest script).
    """
    from app.rag.embedder import embedder

    vectors: list[list[float]] = []
    for i in range(0, len(chunks), _EMBED_BATCH_SIZE):
        batch = chunks[i : i + _EMBED_BATCH_SIZE]
        batch_vecs = embedder.embed_batch([c.text for c in batch])
        vectors.extend(batch_vecs)
        if progress_callback:
            progress_callback(len(batch))

    return vectors


def _chunk_to_meta(c: Chunk) -> dict:
    """Serialise a Chunk to a JSON-safe metadata dict for persistence."""
    return {
        "text":          c.text,
        "source":        c.source,
        "page":          c.page,
        "page_number":   c.page,        # alias used by retriever
        "doc_type":      c.doc_type,
        "drug_names":    c.metadata.get("drug_names", []),
        "drug_name":     (c.metadata.get("drug_names") or ["unknown"])[0],
        "section":       c.metadata.get("section", ""),
        "severity_hint": c.metadata.get("severity_hint", "NONE"),
        "chunk_index":   c.chunk_index,
    }


# ---------------------------------------------------------------------------
# FAISS backend
# ---------------------------------------------------------------------------

def index_to_faiss(
    chunks: list[Chunk],
    progress_callback=None,
) -> IndexStats:
    """Embed chunks and write a FAISS IndexFlatIP + metadata pickle."""
    import faiss

    t0 = time.monotonic()
    errors: list[str] = []

    logger.info("Embedding %d chunks for FAISS...", len(chunks))
    vectors = _embed_chunks(chunks, progress_callback)

    matrix = np.array(vectors, dtype="float32")
    dim = matrix.shape[1]

    index = faiss.IndexFlatIP(dim)
    index.add(matrix)

    # Persist
    out = Path(settings.faiss_index_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    faiss_file = out.with_suffix(".faiss")
    meta_file  = out.with_suffix(".pkl")

    # Merge with existing index if one already exists (incremental ingestion)
    if faiss_file.exists() and meta_file.exists():
        try:
            existing_index = faiss.read_index(str(faiss_file))
            with open(meta_file, "rb") as fh:
                existing_meta: list[dict] = pickle.load(fh)
            existing_index.add(matrix)
            index = existing_index
            new_meta = existing_meta + [_chunk_to_meta(c) for c in chunks]
            logger.info("Merged with existing FAISS index (%d existing vectors)", existing_index.ntotal - len(chunks))
        except Exception as exc:
            logger.warning("Could not merge with existing index, overwriting: %s", exc)
            errors.append(f"Merge skipped: {exc}")
            new_meta = [_chunk_to_meta(c) for c in chunks]
    else:
        new_meta = [_chunk_to_meta(c) for c in chunks]

    faiss.write_index(index, str(faiss_file))
    with open(meta_file, "wb") as fh:
        pickle.dump(new_meta, fh)

    elapsed = time.monotonic() - t0
    logger.info(
        "FAISS index saved: %d vectors → %s (%.1fs)",
        index.ntotal, faiss_file, elapsed
    )

    return IndexStats(
        backend="faiss",
        total_chunks=len(chunks),
        vectors_written=len(chunks),
        elapsed_seconds=elapsed,
        index_path=str(faiss_file),
        errors=errors,
    )


# ---------------------------------------------------------------------------
# OpenSearch Serverless backend
# ---------------------------------------------------------------------------

_OS_INDEX_MAPPING = {
    "settings": {
        "index": {
            "knn": True,
            "knn.algo_param.ef_search": 512,
        }
    },
    "mappings": {
        "properties": {
            "embedding":     {"type": "knn_vector", "dimension": 1024,
                              "method": {"name": "hnsw", "space_type": "innerproduct",
                                         "engine": "faiss"}},
            "text":          {"type": "text"},
            "source":        {"type": "keyword"},
            "page_number":   {"type": "integer"},
            "drug_name":     {"type": "keyword"},
            "drug_names":    {"type": "keyword"},
            "section":       {"type": "keyword"},
            "severity_hint": {"type": "keyword"},
            "doc_type":      {"type": "keyword"},
            "chunk_index":   {"type": "integer"},
        }
    },
}


def _get_os_client():
    from opensearchpy import OpenSearch, RequestsHttpConnection
    from requests_aws4auth import AWS4Auth
    import boto3

    creds = boto3.Session().get_credentials()
    auth = AWS4Auth(
        creds.access_key,
        creds.secret_key,
        settings.aws_region,
        "aoss",
        session_token=creds.token,
    )
    return OpenSearch(
        hosts=[{"host": settings.opensearch_endpoint, "port": 443}],
        http_auth=auth,
        use_ssl=True,
        connection_class=RequestsHttpConnection,
        timeout=60,
    )


def _ensure_os_index(client, index_name: str) -> None:
    if not client.indices.exists(index=index_name):
        client.indices.create(index=index_name, body=_OS_INDEX_MAPPING)
        logger.info("Created OpenSearch index: %s", index_name)
    else:
        logger.debug("OpenSearch index already exists: %s", index_name)


def index_to_opensearch(
    chunks: list[Chunk],
    progress_callback=None,
) -> IndexStats:
    """Embed chunks and bulk-index into Amazon OpenSearch Serverless."""
    from opensearchpy import helpers as os_helpers

    t0 = time.monotonic()
    errors: list[str] = []

    client = _get_os_client()
    _ensure_os_index(client, settings.opensearch_index)

    logger.info("Embedding %d chunks for OpenSearch...", len(chunks))
    vectors = _embed_chunks(chunks, progress_callback)

    written = 0
    for batch_start in range(0, len(chunks), _OS_BULK_BATCH_SIZE):
        batch_chunks  = chunks[batch_start : batch_start + _OS_BULK_BATCH_SIZE]
        batch_vectors = vectors[batch_start : batch_start + _OS_BULK_BATCH_SIZE]

        actions = []
        for chunk, vec in zip(batch_chunks, batch_vectors):
            doc = _chunk_to_meta(chunk)
            doc["embedding"] = vec
            actions.append({
                "_index":  settings.opensearch_index,
                "_source": doc,
            })

        try:
            success, failed = os_helpers.bulk(
                client, actions, raise_on_error=False, stats_only=False
            )
            written += success
            for item in failed:
                err_msg = str(item)[:120]
                errors.append(err_msg)
                logger.warning("OS bulk error: %s", err_msg)
        except Exception as exc:
            errors.append(str(exc))
            logger.error("OpenSearch bulk batch failed: %s", exc)

    elapsed = time.monotonic() - t0
    logger.info(
        "OpenSearch index '%s': %d/%d vectors written (%.1fs)",
        settings.opensearch_index, written, len(chunks), elapsed
    )

    return IndexStats(
        backend="opensearch",
        total_chunks=len(chunks),
        vectors_written=written,
        elapsed_seconds=elapsed,
        index_path=f"{settings.opensearch_endpoint}/{settings.opensearch_index}",
        errors=errors,
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def index_chunks(
    chunks: list[Chunk],
    progress_callback=None,
) -> IndexStats:
    """Route chunks to the configured backend and return IndexStats."""
    if not chunks:
        logger.warning("index_chunks called with empty chunk list")
        return IndexStats(
            backend=settings.vector_store_type,
            total_chunks=0,
            vectors_written=0,
            elapsed_seconds=0.0,
            index_path="",
        )

    if settings.vector_store_type == "opensearch":
        return index_to_opensearch(chunks, progress_callback)

    # Default: FAISS (also covers "faiss" and "bedrock_kb" — KB uses S3, not this indexer)
    return index_to_faiss(chunks, progress_callback)
