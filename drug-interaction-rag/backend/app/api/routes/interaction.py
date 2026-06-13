"""POST /api/v1/check-interaction — RAG drug interaction analysis."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import InteractionRequest, InteractionResponse
from app.rag.pipeline import rag_pipeline
from app.utils.db import get_db
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post(
    "/check-interaction",
    response_model=InteractionResponse,
    summary="Analyse a drug-drug interaction",
    response_description="Structured interaction analysis with severity, mechanism, and management guidance",
    responses={
        422: {"description": "Validation error (e.g. same drug entered twice)"},
        429: {"description": "Rate limit exceeded — 30 requests/minute per IP"},
        503: {"description": "Bedrock service temporarily unavailable"},
        500: {"description": "Internal pipeline error"},
    },
)
async def check_interaction(
    request: Request,
    payload: InteractionRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Run the full RAG pipeline for a drug pair:

    1. **Retrieve** — embed the query and fetch top-5 chunks from the vector store.
    2. **Generate** — call Claude via Bedrock with the retrieved context.
    3. **Cache** — result is cached in Redis for 1 hour (same pair = instant response).
    4. **Log** — every query is persisted to PostgreSQL for history and analytics.

    The `confidence_score` reflects how well the knowledge base covers this pair
    (mean cosine similarity of retrieved chunks). A low score means the answer is
    based on limited evidence — treat with extra caution.
    """
    request_id: str = getattr(request.state, "request_id", "")
    client_ip: str = request.client.host if request.client else "unknown"

    try:
        result = await rag_pipeline.run(
            drug_a=payload.drug_a,
            drug_b=payload.drug_b,
            patient_context=payload.patient_context,
            request_id=request_id,
            client_ip=client_ip,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except TimeoutError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        logger.error("RAG pipeline error", error=str(exc), exc_info=True)
        raise HTTPException(status_code=500, detail="Interaction analysis failed. Please try again.")

    return result
