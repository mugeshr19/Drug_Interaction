"""GET /api/v1/history — paginated interaction query history."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db_models import InteractionLog
from app.models.schemas import HistoryEntry, SeverityLevel, severity_color
from app.utils.db import get_db

router = APIRouter()


@router.get(
    "/history",
    response_model=list[HistoryEntry],
    summary="Retrieve interaction query history",
    response_description="Paginated list of past drug interaction queries, newest first",
)
async def get_history(
    skip: int = Query(0, ge=0, description="Number of records to skip (for pagination)"),
    limit: int = Query(20, ge=1, le=100, description="Maximum records to return"),
    drug: Optional[str] = Query(
        None,
        max_length=100,
        description="Filter by drug name (matches drug_a OR drug_b, case-insensitive)",
    ),
    severity: Optional[SeverityLevel] = Query(
        None,
        description="Filter by severity level",
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns recent interaction log entries from PostgreSQL, newest first.

    Supports optional filtering by drug name and/or severity level.
    Use ``skip`` + ``limit`` for cursor-style pagination.
    """
    stmt = select(InteractionLog).order_by(InteractionLog.created_at.desc())

    if drug:
        drug_lower = f"%{drug.lower()}%"
        from sqlalchemy import or_, func
        stmt = stmt.where(
            or_(
                func.lower(InteractionLog.drug_a).like(drug_lower),
                func.lower(InteractionLog.drug_b).like(drug_lower),
            )
        )

    if severity:
        stmt = stmt.where(InteractionLog.severity == severity.value)

    stmt = stmt.offset(skip).limit(limit)
    result = await db.execute(stmt)
    rows = result.scalars().all()

    # Hydrate severity_color since it's not persisted in the DB
    entries: list[HistoryEntry] = []
    for row in rows:
        entry = HistoryEntry.model_validate(row)
        try:
            entry.severity_color = severity_color(SeverityLevel(row.severity))
        except ValueError:
            entry.severity_color = "#6B7280"   # gray for unknown
        entries.append(entry)

    return entries
