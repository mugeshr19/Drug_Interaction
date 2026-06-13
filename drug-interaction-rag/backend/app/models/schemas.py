"""Pydantic v2 request/response schemas.

All ``Field(...)`` descriptions appear verbatim in the OpenAPI /docs UI.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Annotated, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class SeverityLevel(str, Enum):
    NONE     = "NONE"
    MINOR    = "MINOR"
    MODERATE = "MODERATE"
    MAJOR    = "MAJOR"


# Hex colours used by the frontend badge component
_SEVERITY_COLORS: dict[SeverityLevel, str] = {
    SeverityLevel.NONE:     "#16A34A",   # green-600
    SeverityLevel.MINOR:    "#CA8A04",   # yellow-600
    SeverityLevel.MODERATE: "#EA580C",   # orange-600
    SeverityLevel.MAJOR:    "#DC2626",   # red-600
}


def severity_color(level: SeverityLevel) -> str:
    return _SEVERITY_COLORS[level]


# ---------------------------------------------------------------------------
# Shared validators
# ---------------------------------------------------------------------------

_DRUG_NAME_RE = re.compile(r"^[A-Za-z0-9 \-'().]+$")


def _validate_drug_name(v: str) -> str:
    v = v.strip()
    if not _DRUG_NAME_RE.match(v):
        raise ValueError("Drug name contains invalid characters")
    return v


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------

class InteractionRequest(BaseModel):
    """Body for POST /api/v1/check-interaction."""

    drug_a: Annotated[str, Field(
        ...,
        min_length=1,
        max_length=100,
        description="First drug name (brand or generic)",
        examples=["warfarin"],
    )]
    drug_b: Annotated[str, Field(
        ...,
        min_length=1,
        max_length=100,
        description="Second drug name (brand or generic)",
        examples=["aspirin"],
    )]
    patient_context: Annotated[Optional[str], Field(
        default=None,
        max_length=500,
        description="Optional free-text patient context (age, comorbidities, renal function, etc.)",
        examples=["elderly, renal impairment, on haemodialysis"],
    )]

    @field_validator("drug_a", "drug_b")
    @classmethod
    def clean_drug_name(cls, v: str) -> str:
        return _validate_drug_name(v)

    @model_validator(mode="after")
    def drugs_must_differ(self) -> "InteractionRequest":
        if self.drug_a.lower().strip() == self.drug_b.lower().strip():
            raise ValueError("drug_a and drug_b must be different drugs")
        return self


# ---------------------------------------------------------------------------
# Response building blocks
# ---------------------------------------------------------------------------

class SourceDetail(BaseModel):
    """A single retrieved source document with excerpt."""

    title: Annotated[str, Field(description="Document title or filename")]
    url: Annotated[Optional[str], Field(
        default=None,
        description="URL or S3 URI to the source document",
    )]
    excerpt: Annotated[Optional[str], Field(
        default=None,
        description="Relevant excerpt from the source used by the LLM",
        max_length=400,
    )]
    page: Annotated[Optional[int], Field(default=None, description="Page number in PDF source")]
    relevance_score: Annotated[float, Field(
        description="Cosine similarity score [0–1] between query and this chunk",
        ge=0.0,
        le=1.0,
    )]


class SourceCitation(BaseModel):
    """Legacy citation model — kept for backwards compatibility."""

    title: str
    source: str
    page: Optional[int] = None
    relevance_score: float


# ---------------------------------------------------------------------------
# Interaction response
# ---------------------------------------------------------------------------

class InteractionResponse(BaseModel):
    """Full drug interaction analysis result returned by the RAG pipeline."""

    drug_a: Annotated[str, Field(description="First drug (normalised to lowercase)")]
    drug_b: Annotated[str, Field(description="Second drug (normalised to lowercase)")]

    severity: Annotated[SeverityLevel, Field(
        description="Clinical severity: MAJOR / MODERATE / MINOR / NONE",
    )]
    severity_color: Annotated[str, Field(
        description="Hex colour code corresponding to severity (for UI badge)",
        examples=["#DC2626"],
    )] = "#16A34A"

    summary: Annotated[str, Field(description="Plain-language 2–3 sentence summary")]
    mechanism: Annotated[str, Field(description="Pharmacokinetic or pharmacodynamic mechanism")]
    clinical_effect: Annotated[str, Field(description="What the patient may experience")]
    management: Annotated[str, Field(description="Clinical management guidance")]
    recommendations: Annotated[list[str], Field(
        description="Ordered list of actionable clinical recommendations",
    )]

    sources: Annotated[list[str], Field(
        description="Source document titles/URIs cited by the LLM",
    )]
    source_details: Annotated[list[SourceDetail], Field(
        default_factory=list,
        description="Enriched source list with excerpts and relevance scores",
    )]
    citations: Annotated[list[SourceCitation], Field(
        default_factory=list,
        description="Legacy citation list (kept for backwards compat)",
    )]

    confidence_score: Annotated[float, Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description=(
            "Mean cosine similarity of top retrieved chunks — proxy for how well "
            "the knowledge base covers this drug pair [0–1]"
        ),
    )]

    disclaimer: Annotated[str, Field(
        description="Mandatory pharmacist disclaimer",
    )]
    cached: Annotated[bool, Field(
        default=False,
        description="True when this response was served from the Redis cache",
    )]
    response_time_ms: Annotated[Optional[int], Field(
        default=None,
        description="Wall-clock time for this request in milliseconds",
    )]
    request_id: Annotated[Optional[str], Field(
        default=None,
        description="Trace ID echoed from the X-Request-ID header",
    )]


# ---------------------------------------------------------------------------
# Drug search
# ---------------------------------------------------------------------------

class DrugSearchResult(BaseModel):
    """Single result in the typeahead drug search response."""

    name: Annotated[str, Field(description="Brand or common name")]
    generic_name: Annotated[Optional[str], Field(
        default=None, description="INN / generic name",
    )]
    drug_class: Annotated[Optional[str], Field(
        default=None, description="Pharmacological class",
    )]
    rxcui: Annotated[Optional[str], Field(
        default=None, description="RxNorm concept unique identifier",
    )]


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------

class HistoryEntry(BaseModel):
    """One row from the interaction_logs table."""

    id: int
    drug_a: str
    drug_b: str
    severity: SeverityLevel
    severity_color: str = "#16A34A"
    summary: str
    confidence_score: Optional[float] = None
    response_time_ms: Optional[int] = None
    request_id: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

class ServiceStatus(BaseModel):
    status: str              # "ok" | "degraded" | "down"
    latency_ms: Optional[int] = None
    detail: Optional[str] = None


class HealthResponse(BaseModel):
    status: str              # "ok" | "degraded"
    version: str
    services: dict[str, ServiceStatus]
