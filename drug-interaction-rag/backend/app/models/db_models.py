"""SQLAlchemy ORM models."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class InteractionLog(Base):
    __tablename__ = "interaction_logs"

    id:               Mapped[int]   = mapped_column(Integer, primary_key=True, index=True)
    drug_a:           Mapped[str]   = mapped_column(String(100), nullable=False, index=True)
    drug_b:           Mapped[str]   = mapped_column(String(100), nullable=False, index=True)
    severity:         Mapped[str]   = mapped_column(String(20),  nullable=False, index=True)
    summary:          Mapped[str]   = mapped_column(Text,        nullable=False)
    raw_response:     Mapped[str]   = mapped_column(Text,        nullable=True)
    confidence_score: Mapped[float] = mapped_column(Float,       nullable=True)
    response_time_ms: Mapped[int]   = mapped_column(Integer,     nullable=True)
    request_id:       Mapped[str]   = mapped_column(String(64),  nullable=True, index=True)
    client_ip:        Mapped[str]   = mapped_column(String(45),  nullable=True)   # IPv4/IPv6
    user_id:          Mapped[str]   = mapped_column(String(100), nullable=True)
    created_at:       Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
