"""RAG orchestration pipeline.

Responsibilities
----------------
1. Retrieve relevant chunks from the vector store (top-k = 5).
2. Generate a structured clinical response via Bedrock Claude.
3. Cache results in Redis keyed on the canonical drug pair (1-hour TTL).
4. Log every query to PostgreSQL with timestamp, drugs, severity, response_time_ms.

Edge cases handled
------------------
- Unknown drugs / empty retrieval  → LLM is still called; response flags insufficient context.
- LLM timeout / Bedrock throttle  → TimeoutError re-raised with a meaningful message.
- Redis unavailable                → Cache silently bypassed; query proceeds normally.
- DB write failure                 → Logged as warning; does NOT fail the user response.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import Any

from app.models.schemas import (
    InteractionResponse,
    SeverityLevel,
    SourceDetail,
    SourceCitation,
    severity_color,
)
from app.rag.generator import generator
from app.rag.retriever import RetrievedChunk, get_retriever
from app.utils.cache import get_redis
from app.utils.logger import get_logger

logger = get_logger(__name__)

_CACHE_TTL = 3600           # 1 hour
_RETRIEVER_TOP_K = 5
_MIN_SCORE_THRESHOLD = 0.3  # discard low-quality chunks before sending to LLM


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _cache_key(drug_a: str, drug_b: str) -> str:
    """Canonical, order-independent cache key for a drug pair."""
    pair = ":".join(sorted([drug_a.lower().strip(), drug_b.lower().strip()]))
    return f"rag:interaction:{hashlib.md5(pair.encode()).hexdigest()}"


def _response_to_dict(response: InteractionResponse) -> dict[str, Any]:
    return response.model_dump(mode="json")


def _response_from_dict(data: dict[str, Any], elapsed_ms: int) -> InteractionResponse:
    response = InteractionResponse.model_validate(data)
    response.cached = True
    response.response_time_ms = elapsed_ms
    return response


def _filter_chunks(chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Drop chunks whose similarity score falls below the quality threshold."""
    filtered = [c for c in chunks if c.similarity_score >= _MIN_SCORE_THRESHOLD]
    if len(filtered) < len(chunks):
        logger.debug(
            "Filtered %d low-score chunks (threshold=%.2f)",
            len(chunks) - len(filtered),
            _MIN_SCORE_THRESHOLD,
        )
    return filtered


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

class RAGPipeline:
    def __init__(self) -> None:
        self._retriever = get_retriever()

    async def run(
        self,
        drug_a: str,
        drug_b: str,
        patient_context: str | None = None,
        request_id: str | None = None,
        client_ip: str | None = None,
    ) -> InteractionResponse:
        """
        Execute the full RAG pipeline for a drug pair.

        Flow
        ----
        cache hit  → return cached InteractionResponse immediately
        cache miss → retrieve → filter → generate → cache → log → return
        """
        drug_a = drug_a.lower().strip()
        drug_b = drug_b.lower().strip()

        if not drug_a or not drug_b:
            raise ValueError("Both drug_a and drug_b must be non-empty strings")

        key = _cache_key(drug_a, drug_b)
        self._client_ip  = client_ip
        self._request_id = request_id

        # ── 1. Cache lookup ──────────────────────────────────────────────
        t_start = time.monotonic()
        cached = await self._cache_get(key)
        if cached is not None:
            elapsed = int((time.monotonic() - t_start) * 1000)
            logger.info("Cache HIT for [%s × %s] (%d ms)", drug_a, drug_b, elapsed)
            return _response_from_dict(cached, elapsed)

        # ── 2. Retrieve ──────────────────────────────────────────────────
        query = f"drug interaction between {drug_a} and {drug_b}"
        logger.info("Retrieving chunks for: %s", query)

        try:
            # Retrieval is synchronous (boto3 / faiss); run in thread pool
            chunks: list[RetrievedChunk] = await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._retriever.retrieve(query, top_k=_RETRIEVER_TOP_K)
            )
        except Exception as exc:
            logger.error("Retrieval failed: %s", exc, exc_info=True)
            chunks = []  # proceed without context; LLM will flag insufficient data

        filtered_chunks = _filter_chunks(chunks)
        logger.info(
            "Retrieved %d chunks (%d above threshold=%.2f)",
            len(chunks),
            len(filtered_chunks),
            _MIN_SCORE_THRESHOLD,
        )

        # ── 3. Generate ──────────────────────────────────────────────────
        try:
            response, raw_text = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: generator.generate(drug_a, drug_b, filtered_chunks, patient_context),
            )
        except TimeoutError as exc:
            logger.error("LLM timeout for [%s × %s]: %s", drug_a, drug_b, exc)
            raise
        except ValueError as exc:
            # JSON parse failure from LLM
            logger.error("LLM parse error for [%s × %s]: %s", drug_a, drug_b, exc)
            raise
        except Exception as exc:
            logger.error("Generation failed for [%s × %s]: %s", drug_a, drug_b, exc, exc_info=True)
            raise

        elapsed_ms = int((time.monotonic() - t_start) * 1000)
        response.response_time_ms = elapsed_ms
        response.cached = False
        response.request_id = request_id
        response.severity_color = severity_color(response.severity)

        # Confidence score = mean cosine similarity of retrieved chunks
        if filtered_chunks:
            response.confidence_score = round(
                sum(c.similarity_score for c in filtered_chunks) / len(filtered_chunks), 4
            )

        # Enrich source_details from retrieved chunks
        response.source_details = [
            SourceDetail(
                title=c.source,
                url=None,
                excerpt=c.chunk_text[:300] if c.chunk_text else None,
                page=c.page_number,
                relevance_score=round(min(max(c.similarity_score, 0.0), 1.0), 4),
            )
            for c in filtered_chunks
        ]
        response.citations = [
            SourceCitation(
                title=c.source,
                source=c.source,
                page=c.page_number,
                relevance_score=round(min(max(c.similarity_score, 0.0), 1.0), 4),
            )
            for c in filtered_chunks
        ]

        logger.info(
            "Generated response [%s × %s] severity=%s in %d ms",
            drug_a,
            drug_b,
            response.severity.value,
            elapsed_ms,
        )

        # ── 4. Cache write ───────────────────────────────────────────────
        await self._cache_set(key, _response_to_dict(response))

        # ── 5. DB log ────────────────────────────────────────────────────
        await self._log_to_db(drug_a, drug_b, response, raw_text, elapsed_ms)

        return response

    # ------------------------------------------------------------------
    # Redis helpers (silent fallback)
    # ------------------------------------------------------------------

    async def _cache_get(self, key: str) -> dict | None:
        try:
            redis = await get_redis()
            value = await redis.get(key)
            return json.loads(value) if value else None
        except Exception as exc:
            logger.warning("Redis GET failed (%s): %s", key, exc)
            return None

    async def _cache_set(self, key: str, data: dict) -> None:
        try:
            redis = await get_redis()
            await redis.setex(key, _CACHE_TTL, json.dumps(data))
            logger.debug("Cached result under key %s (TTL=%ds)", key, _CACHE_TTL)
        except Exception as exc:
            logger.warning("Redis SET failed (%s): %s", key, exc)

    # ------------------------------------------------------------------
    # PostgreSQL log (non-blocking; does NOT fail the request on error)
    # ------------------------------------------------------------------

    async def _log_to_db(
        self,
        drug_a: str,
        drug_b: str,
        response: InteractionResponse,
        raw_text: str,
        elapsed_ms: int,
    ) -> None:
        try:
            from app.models.db_models import InteractionLog
            from app.utils.db import AsyncSessionFactory

            async with AsyncSessionFactory() as session:
                log = InteractionLog(
                    drug_a=drug_a,
                    drug_b=drug_b,
                    severity=response.severity.value,
                    summary=response.summary,
                    raw_response=raw_text,
                    confidence_score=response.confidence_score,
                    response_time_ms=elapsed_ms,
                    request_id=response.request_id,
                    client_ip=self._client_ip,
                )
                session.add(log)
                await session.commit()
            logger.debug("Interaction logged to DB", drug_a=drug_a, drug_b=drug_b)
        except Exception as exc:
            logger.warning("DB log failed", drug_a=drug_a, drug_b=drug_b, error=str(exc))


# Module-level singleton used by API routes
rag_pipeline = RAGPipeline()
