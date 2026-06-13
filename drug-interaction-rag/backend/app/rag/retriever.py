"""Vector search retriever.

Backends
--------
- ``faiss``      — FAISS IndexFlatIP (cosine on Titan-normalised vectors), local dev
- ``bedrock_kb`` — Amazon Bedrock Knowledge Bases RetrieveAPI, managed AWS
- ``opensearch`` — Amazon OpenSearch Serverless k-NN, AWS production
"""

from __future__ import annotations

import pickle
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.config import settings
from app.rag.embedder import embedder
from app.utils.logger import get_logger

logger = get_logger(__name__)

_MIN_SIMILARITY = 0.0   # accept all scored chunks; caller may filter


@dataclass
class RetrievedChunk:
    chunk_text: str
    source: str
    page_number: int | None
    drug_name: str          # primary drug referenced in the chunk
    similarity_score: float
    # Keep legacy alias so existing code that reads .text still works
    extra: dict = field(default_factory=dict)

    @property
    def text(self) -> str:          # backwards-compat shim
        return self.chunk_text


# ---------------------------------------------------------------------------
# FAISS (local)
# ---------------------------------------------------------------------------

class FAISSRetriever:
    """Cosine-similarity retriever backed by a persisted FAISS flat index."""

    def __init__(self) -> None:
        import faiss  # lazy — not installed in cloud env

        self._faiss = faiss
        self.index_path = Path(settings.faiss_index_path)
        self.index: "faiss.Index | None" = None
        self.metadata: list[dict] = []
        self._load()

    def _load(self) -> None:
        idx_file = self.index_path.with_suffix(".faiss")
        meta_file = self.index_path.with_suffix(".pkl")
        if idx_file.exists() and meta_file.exists():
            self.index = self._faiss.read_index(str(idx_file))
            with open(meta_file, "rb") as fh:
                self.metadata = pickle.load(fh)
            logger.info("FAISS index loaded — %d vectors", self.index.ntotal)
        else:
            logger.warning("FAISS index not found at %s — retriever will return empty results", self.index_path)

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievedChunk]:
        if self.index is None or self.index.ntotal == 0:
            logger.warning("FAISS index is empty; returning no chunks")
            return []

        vec = np.array([embedder.embed(query)], dtype="float32")
        raw_scores, indices = self.index.search(vec, top_k)

        results: list[RetrievedChunk] = []
        for score, idx in zip(raw_scores[0], indices[0]):
            if idx < 0:
                continue
            meta = self.metadata[idx]
            results.append(
                RetrievedChunk(
                    chunk_text=meta["text"],
                    source=meta.get("source", "unknown"),
                    page_number=meta.get("page"),
                    drug_name=meta.get("drug_name", "unknown"),
                    similarity_score=float(score),  # IndexFlatIP → dot product == cosine on normalised vecs
                )
            )
        return results


# ---------------------------------------------------------------------------
# Bedrock Knowledge Base
# ---------------------------------------------------------------------------

class BedrockKBRetriever:
    """Uses Amazon Bedrock Knowledge Bases Retrieve API — no self-managed index."""

    def __init__(self) -> None:
        import boto3
        self._client = boto3.client("bedrock-agent-runtime", region_name=settings.aws_region)
        self.kb_id = settings.bedrock_knowledge_base_id
        if not self.kb_id:
            raise ValueError("BEDROCK_KNOWLEDGE_BASE_ID must be set for bedrock_kb vector store type")

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievedChunk]:
        response = self._client.retrieve(
            knowledgeBaseId=self.kb_id,
            retrievalQuery={"text": query},
            retrievalConfiguration={
                "vectorSearchConfiguration": {"numberOfResults": top_k}
            },
        )

        results: list[RetrievedChunk] = []
        for item in response.get("retrievalResults", []):
            content = item.get("content", {})
            location = item.get("location", {})
            score = item.get("score", 0.0)

            # Normalise source location across S3 / web / confluence origins
            source = (
                location.get("s3Location", {}).get("uri")
                or location.get("webLocation", {}).get("url")
                or "bedrock-kb"
            )
            metadata = item.get("metadata", {})
            results.append(
                RetrievedChunk(
                    chunk_text=content.get("text", ""),
                    source=source,
                    page_number=int(metadata.get("page_number", 0)) or None,
                    drug_name=metadata.get("drug_name", "unknown"),
                    similarity_score=float(score),
                )
            )
        return results


# ---------------------------------------------------------------------------
# OpenSearch Serverless
# ---------------------------------------------------------------------------

class OpenSearchRetriever:
    """k-NN retriever backed by Amazon OpenSearch Serverless."""

    def __init__(self) -> None:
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
        self._client = OpenSearch(
            hosts=[{"host": settings.opensearch_endpoint, "port": 443}],
            http_auth=auth,
            use_ssl=True,
            connection_class=RequestsHttpConnection,
        )
        self._index = settings.opensearch_index

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievedChunk]:
        vector = embedder.embed(query)
        body = {
            "size": top_k,
            "query": {"knn": {"embedding": {"vector": vector, "k": top_k}}},
        }
        resp = self._client.search(index=self._index, body=body)
        return [
            RetrievedChunk(
                chunk_text=hit["_source"]["text"],
                source=hit["_source"].get("source", "unknown"),
                page_number=hit["_source"].get("page_number"),
                drug_name=hit["_source"].get("drug_name", "unknown"),
                similarity_score=float(hit["_score"]),
            )
            for hit in resp["hits"]["hits"]
        ]


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def get_retriever() -> FAISSRetriever | BedrockKBRetriever | OpenSearchRetriever:
    vtype = settings.vector_store_type
    if vtype == "bedrock_kb":
        return BedrockKBRetriever()
    if vtype == "opensearch":
        return OpenSearchRetriever()
    return FAISSRetriever()
