"""Semantic chunker for drug interaction documents.

Strategy per document type
--------------------------
- ``drugbank_csv``  — One chunk per RawDocument (already one drug pair per doc).
  No splitting needed; description is self-contained.
- ``fda_pdf``       — Sentence-boundary semantic chunking within each section block.
  Sentences are grouped until the token budget (512 tokens, 50-token overlap) is
  reached, then a new chunk starts. Section boundary = hard split.
- ``json_kb``       — Same sentence-boundary strategy as fda_pdf.
- ``generic``       — Sentence-boundary strategy, no section awareness.

Token counting
--------------
Uses ``tiktoken`` (cl100k_base, same tokeniser family as Titan/Claude) for accurate
token counts. Falls back to ``len(text) // 4`` if tiktoken is unavailable.

Chunk metadata schema (required)
---------------------------------
{
    "drug_names":     list[str],   # drugs referenced in this chunk
    "source":         str,         # originating filename / URI
    "section":        str,         # FDA section or "DRUG INTERACTIONS" etc.
    "severity_hint":  str,         # MAJOR | MODERATE | MINOR | NONE
}
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.ingestion.loader import RawDocument
from app.utils.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Token counter
# ---------------------------------------------------------------------------

def _make_token_counter():
    try:
        import tiktoken
        enc = tiktoken.get_encoding("cl100k_base")
        return lambda text: len(enc.encode(text))
    except ImportError:
        logger.warning("tiktoken not installed — using character/4 approximation for token counts")
        return lambda text: len(text) // 4


_count_tokens = _make_token_counter()

# ---------------------------------------------------------------------------
# Sentence splitter (no NLTK / spaCy dependency)
# ---------------------------------------------------------------------------

# Splits on sentence-ending punctuation followed by whitespace or end-of-string.
# Handles common abbreviations: Dr., Fig., vs., etc.
_ABBREV = re.compile(
    r"\b(?:Dr|Mr|Mrs|Ms|Prof|Sr|Jr|Fig|vs|etc|approx|e\.g|i\.e)\.",
    re.I,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _split_sentences(text: str) -> list[str]:
    """Split *text* into sentences using punctuation heuristics."""
    # Temporarily replace abbreviation periods to avoid false splits
    placeholder = text
    abbrevs_found: list[str] = []
    for m in _ABBREV.finditer(text):
        token = m.group()
        replacement = token.replace(".", "\x00")
        placeholder = placeholder.replace(token, replacement, 1)
        abbrevs_found.append(token)

    raw_sentences = _SENTENCE_END.split(placeholder)
    sentences = [s.replace("\x00", ".").strip() for s in raw_sentences if s.strip()]
    return sentences


# ---------------------------------------------------------------------------
# Chunk data model
# ---------------------------------------------------------------------------

@dataclass
class Chunk:
    text: str
    source: str
    page: int | None
    chunk_index: int
    doc_type: str
    metadata: dict[str, Any] = field(default_factory=dict)

    # Convenience accessors used downstream
    @property
    def drug_names(self) -> list[str]:
        return self.metadata.get("drug_names", [])

    @property
    def section(self) -> str:
        return self.metadata.get("section", "")

    @property
    def severity_hint(self) -> str:
        return self.metadata.get("severity_hint", "NONE")


# ---------------------------------------------------------------------------
# Per-source chunking strategies
# ---------------------------------------------------------------------------

def _chunk_drugbank_row(doc: RawDocument, chunk_index: int) -> Chunk:
    """One RawDocument = one drug-pair interaction → emit exactly one Chunk."""
    return Chunk(
        text=doc.text,
        source=doc.source,
        page=doc.page,
        chunk_index=chunk_index,
        doc_type=doc.doc_type,
        metadata={
            "drug_names":    doc.metadata.get("drug_names", []),
            "source":        doc.source,
            "section":       doc.metadata.get("section", "DRUG INTERACTIONS"),
            "severity_hint": doc.metadata.get("severity_hint", "NONE"),
        },
    )


def _chunk_semantic(
    doc: RawDocument,
    start_index: int,
    chunk_tokens: int = 512,
    overlap_tokens: int = 50,
) -> list[Chunk]:
    """
    Group sentences into token-budgeted chunks with sentence-level overlap.

    The overlap is implemented by carrying forward the last N tokens worth of
    sentences from the previous chunk into the start of the next one —
    preserving semantic continuity at boundaries.
    """
    sentences = _split_sentences(doc.text)
    if not sentences:
        return []

    base_meta = {
        "drug_names":    doc.metadata.get("drug_names", []),
        "source":        doc.source,
        "section":       doc.metadata.get("section", "GENERAL"),
        "severity_hint": doc.metadata.get("severity_hint", "NONE"),
    }

    chunks: list[Chunk] = []
    current_sentences: list[str] = []
    current_tokens: int = 0
    idx = start_index

    for sentence in sentences:
        s_tokens = _count_tokens(sentence)

        # If a single sentence exceeds the budget, emit it alone
        if s_tokens >= chunk_tokens:
            if current_sentences:
                chunks.append(_make_chunk(current_sentences, doc, idx, base_meta))
                idx += 1
            chunks.append(_make_chunk([sentence], doc, idx, base_meta))
            idx += 1
            current_sentences = []
            current_tokens = 0
            continue

        if current_tokens + s_tokens > chunk_tokens and current_sentences:
            chunks.append(_make_chunk(current_sentences, doc, idx, base_meta))
            idx += 1
            # Overlap: roll back sentences until we've shed >= (chunk_tokens - overlap_tokens) tokens
            overlap_sentences: list[str] = []
            overlap_count = 0
            for s in reversed(current_sentences):
                t = _count_tokens(s)
                if overlap_count + t > overlap_tokens:
                    break
                overlap_sentences.insert(0, s)
                overlap_count += t
            current_sentences = overlap_sentences
            current_tokens = overlap_count

        current_sentences.append(sentence)
        current_tokens += s_tokens

    if current_sentences:
        chunks.append(_make_chunk(current_sentences, doc, idx, base_meta))

    return chunks


def _make_chunk(
    sentences: list[str],
    doc: RawDocument,
    idx: int,
    base_meta: dict[str, Any],
) -> Chunk:
    return Chunk(
        text=" ".join(sentences),
        source=doc.source,
        page=doc.page,
        chunk_index=idx,
        doc_type=doc.doc_type,
        metadata=dict(base_meta),
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def chunk_document(
    doc: RawDocument,
    chunk_tokens: int = 512,
    overlap_tokens: int = 50,
    _start_index: int = 0,
) -> list[Chunk]:
    """
    Chunk a single RawDocument using the appropriate strategy for its doc_type.

    Parameters
    ----------
    chunk_tokens:    target token budget per chunk (approximate)
    overlap_tokens:  how many tokens of the previous chunk to carry forward
    _start_index:    global chunk counter offset (used when batching)
    """
    if doc.doc_type == "drugbank_csv":
        return [_chunk_drugbank_row(doc, _start_index)]

    return _chunk_semantic(doc, _start_index, chunk_tokens, overlap_tokens)


def chunk_documents(
    docs: list[RawDocument],
    chunk_tokens: int = 512,
    overlap_tokens: int = 50,
) -> list[Chunk]:
    """Chunk all documents and return a flat list with global chunk indices."""
    all_chunks: list[Chunk] = []
    for doc in docs:
        doc_chunks = chunk_document(
            doc,
            chunk_tokens=chunk_tokens,
            overlap_tokens=overlap_tokens,
            _start_index=len(all_chunks),
        )
        all_chunks.extend(doc_chunks)

    _log_stats(all_chunks)
    return all_chunks


def _log_stats(chunks: list[Chunk]) -> None:
    by_type: dict[str, int] = {}
    for c in chunks:
        by_type[c.doc_type] = by_type.get(c.doc_type, 0) + 1
    breakdown = ", ".join(f"{t}={n}" for t, n in sorted(by_type.items()))
    logger.info("Chunking complete — %d total chunks (%s)", len(chunks), breakdown)
