#!/usr/bin/env python3
"""End-to-end data ingestion pipeline for the Drug Interaction RAG system.

Usage
-----
    # Ingest all files in data/raw/ (default)
    python scripts/ingest_data.py

    # Specific directory and tuning options
    python scripts/ingest_data.py --data-dir data/raw --chunk-tokens 512 --overlap-tokens 50

    # Dry-run: load and chunk only, skip embedding + indexing
    python scripts/ingest_data.py --dry-run

Pipeline stages
---------------
  [1/4] LOAD   — dispatch each file to the correct typed loader
  [2/4] CHUNK  — semantic chunking with token budget + overlap
  [3/4] EMBED  — Titan Embeddings v2 (with live progress bar)
  [4/4] INDEX  — write to FAISS or OpenSearch Serverless
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Make backend/app importable when this script is run from the project root
# ---------------------------------------------------------------------------
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from tqdm import tqdm

from app.ingestion.chunker import Chunk, chunk_documents
from app.ingestion.indexer import IndexStats, index_chunks
from app.ingestion.loader import (
    RawDocument,
    load_directory,
    DrugBankCSVLoader,
    FDALabelPDFLoader,
    JSONKnowledgeBaseLoader,
)
from app.utils.logger import get_logger

logger = get_logger("ingest_data")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _bar(desc: str, total: int, unit: str = "it") -> tqdm:
    return tqdm(
        total=total,
        desc=f"  {desc}",
        unit=unit,
        ncols=90,
        bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} {unit} [{elapsed}<{remaining}]",
        colour="cyan",
    )


def _print_header(text: str) -> None:
    print(f"\n{'─' * 60}")
    print(f"  {text}")
    print(f"{'─' * 60}")


def _print_load_table(docs: list[RawDocument]) -> None:
    from collections import Counter
    by_type  = Counter(d.doc_type for d in docs)
    by_source = Counter(d.source for d in docs)

    print(f"\n  {'Source file':<40} {'Type':<15} {'Docs':>6}")
    print(f"  {'─'*40} {'─'*15} {'─'*6}")
    for source, count in sorted(by_source.items()):
        doc_type = next((d.doc_type for d in docs if d.source == source), "generic")
        print(f"  {source:<40} {doc_type:<15} {count:>6}")
    print(f"\n  Total docs loaded : {len(docs)}")
    print(f"  By type           : " + ", ".join(f"{t}={n}" for t, n in sorted(by_type.items())))


def _print_chunk_table(chunks: list[Chunk]) -> None:
    from collections import Counter
    by_section  = Counter(c.section for c in chunks)
    by_severity = Counter(c.severity_hint for c in chunks)
    by_type     = Counter(c.doc_type for c in chunks)

    print(f"\n  Total chunks : {len(chunks)}")
    print(f"  By doc type  : " + ", ".join(f"{t}={n}" for t, n in sorted(by_type.items())))
    print(f"  By severity  : " + ", ".join(f"{s}={n}" for s, n in sorted(by_severity.items())))

    top_sections = by_section.most_common(5)
    print(f"  Top sections :")
    for sec, count in top_sections:
        print(f"    • {sec:<40} {count:>5} chunks")


def _print_final_summary(
    n_docs: int,
    n_chunks: int,
    stats: IndexStats,
    total_elapsed: float,
) -> None:
    _print_header("INGESTION SUMMARY")
    print(f"  Documents loaded : {n_docs}")
    print(f"  Chunks created   : {n_chunks}")
    print(stats)
    print(f"  Total wall time  : {total_elapsed:.1f}s")
    if stats.errors:
        print(f"\n  ⚠  {len(stats.errors)} indexing error(s) — check logs for details")
    else:
        print("\n  ✓  Ingestion completed with no errors")


# ---------------------------------------------------------------------------
# Stage functions
# ---------------------------------------------------------------------------

def stage_load(data_dir: Path) -> list[RawDocument]:
    _print_header("[1/4] LOADING DOCUMENTS")
    t0 = time.monotonic()

    # Enumerate files first so we can show a per-file progress bar
    supported = [p for p in sorted(data_dir.iterdir()) if p.suffix.lower() in (".csv", ".pdf", ".json")]
    if not supported:
        logger.error("No supported files (.csv, .pdf, .json) found in %s", data_dir)
        sys.exit(1)

    csv_loader  = DrugBankCSVLoader()
    pdf_loader  = FDALabelPDFLoader()
    json_loader = JSONKnowledgeBaseLoader()
    dispatch    = {".csv": csv_loader.load, ".pdf": pdf_loader.load, ".json": json_loader.load}

    all_docs: list[RawDocument] = []
    with _bar("Loading files", len(supported), unit="file") as bar:
        for path in supported:
            loader_fn = dispatch[path.suffix.lower()]
            docs = loader_fn(path)
            all_docs.extend(docs)
            bar.set_postfix({"file": path.name, "docs": len(docs)})
            bar.update(1)

    elapsed = time.monotonic() - t0
    print(f"\n  Loaded {len(all_docs)} documents in {elapsed:.1f}s")
    _print_load_table(all_docs)
    return all_docs


def stage_chunk(
    docs: list[RawDocument],
    chunk_tokens: int,
    overlap_tokens: int,
) -> list[Chunk]:
    _print_header("[2/4] CHUNKING DOCUMENTS")
    t0 = time.monotonic()

    with _bar("Chunking", len(docs), unit="doc") as bar:
        all_chunks: list[Chunk] = []
        for doc in docs:
            from app.ingestion.chunker import chunk_document
            doc_chunks = chunk_document(
                doc,
                chunk_tokens=chunk_tokens,
                overlap_tokens=overlap_tokens,
                _start_index=len(all_chunks),
            )
            all_chunks.extend(doc_chunks)
            bar.set_postfix({"type": doc.doc_type, "chunks_so_far": len(all_chunks)})
            bar.update(1)

    elapsed = time.monotonic() - t0
    print(f"\n  Chunked {len(docs)} docs → {len(all_chunks)} chunks in {elapsed:.1f}s")
    _print_chunk_table(all_chunks)
    return all_chunks


def stage_index(chunks: list[Chunk]) -> IndexStats:
    from app.config import settings
    _print_header(f"[3-4/4] EMBEDDING + INDEXING ({settings.vector_store_type.upper()})")
    print(f"  Embedding model  : {settings.bedrock_embedding_model_id}")
    print(f"  Target store     : {settings.vector_store_type}")

    # The progress bar is driven by the indexer via progress_callback
    with _bar("Embedding + indexing", len(chunks), unit="chunk") as bar:
        def _progress(n: int) -> None:
            bar.update(n)

        stats = index_chunks(chunks, progress_callback=_progress)

    return stats


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ingest drug documents into the RAG vector store",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--data-dir",
        default="data/raw",
        help="Directory containing source files (.csv, .pdf, .json)",
    )
    parser.add_argument(
        "--chunk-tokens",
        type=int,
        default=512,
        help="Target token count per chunk",
    )
    parser.add_argument(
        "--overlap-tokens",
        type=int,
        default=50,
        help="Token overlap between consecutive chunks",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Load and chunk only — skip embedding and indexing (no AWS calls)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    data_dir = Path(args.data_dir)

    if not data_dir.exists():
        logger.error("Data directory not found: %s", data_dir)
        sys.exit(1)

    print("\n╔══════════════════════════════════════════════════════╗")
    print("║     Drug Interaction RAG — Data Ingestion Pipeline    ║")
    print("╚══════════════════════════════════════════════════════╝")
    print(f"\n  Source directory : {data_dir.resolve()}")
    print(f"  Chunk tokens     : {args.chunk_tokens}")
    print(f"  Overlap tokens   : {args.overlap_tokens}")
    if args.dry_run:
        print("  Mode             : DRY RUN (no embedding / indexing)")

    wall_start = time.monotonic()

    # Stage 1 — Load
    docs = stage_load(data_dir)

    # Stage 2 — Chunk
    chunks = stage_chunk(docs, args.chunk_tokens, args.overlap_tokens)

    if args.dry_run:
        _print_header("DRY RUN COMPLETE")
        print(f"  Would index {len(chunks)} chunks (embedding skipped)")
        sys.exit(0)

    # Stages 3+4 — Embed + Index
    stats = stage_index(chunks)

    # Final summary
    total_elapsed = time.monotonic() - wall_start
    _print_final_summary(len(docs), len(chunks), stats, total_elapsed)


if __name__ == "__main__":
    main()
