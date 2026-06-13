"""Embedding generation using Amazon Titan Embeddings v2."""

from __future__ import annotations

import json

import boto3
import numpy as np

from app.config import settings
from app.utils.logger import get_logger

logger = get_logger(__name__)


class TitanEmbedder:
    def __init__(self) -> None:
        self._client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
        self.model_id = settings.bedrock_embedding_model_id
        self.dimension = 1024  # Titan Embeddings v2 output dimension

    def embed(self, text: str) -> list[float]:
        """Return a normalised 1024-dim embedding for *text*."""
        body = json.dumps(
            {"inputText": text, "dimensions": self.dimension, "normalize": True}
        )
        response = self._client.invoke_model(
            modelId=self.model_id,
            contentType="application/json",
            accept="application/json",
            body=body,
        )
        return json.loads(response["body"].read())["embedding"]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Embed a list of texts sequentially (Titan v2 has no batch API)."""
        return [self.embed(t) for t in texts]

    @staticmethod
    def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
        """Return cosine similarity in [-1, 1]. Vectors are pre-normalised by Titan."""
        a, b = np.array(vec_a, dtype="float32"), np.array(vec_b, dtype="float32")
        denom = np.linalg.norm(a) * np.linalg.norm(b)
        return float(np.dot(a, b) / denom) if denom > 0 else 0.0


embedder = TitanEmbedder()
