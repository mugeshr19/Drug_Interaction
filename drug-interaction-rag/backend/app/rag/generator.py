"""LLM response generator using Amazon Bedrock Claude (claude-sonnet-4-6).

Produces a structured, clinically-graded drug interaction analysis with:
- Severity: MAJOR / MODERATE / MINOR / NONE
- Mechanism, clinical effect, management guidance
- Actionable recommendations
- Source citations and mandatory pharmacist disclaimer
"""

from __future__ import annotations

import json
import re

import boto3
from botocore.exceptions import ClientError

from app.config import settings
from app.models.schemas import InteractionResponse, SeverityLevel, SourceCitation
from app.rag.retriever import RetrievedChunk
from app.utils.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Prompt templates
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a clinical pharmacist AI assistant specialised in drug-drug interactions.
You have access to peer-reviewed pharmacology literature provided in the CONTEXT block.

Rules you MUST follow:
1. Base your analysis ONLY on the supplied CONTEXT. If the context is insufficient,
   state that clearly in the summary field — do NOT fabricate clinical data.
2. Always assign one of these severity levels: MAJOR, MODERATE, MINOR, NONE.
   - MAJOR: may be life-threatening or require major intervention.
   - MODERATE: may result in significant patient deterioration; monitor closely.
   - MINOR: minimally clinically significant; annoying but not dangerous.
   - NONE: no clinically meaningful interaction found.
3. Cite every source document used (title / URI as provided in CONTEXT).
4. Suggest at least one clinical alternative when severity is MAJOR or MODERATE.
5. ALWAYS append the standard disclaimer at the end.
6. Respond with ONLY a single valid JSON object — no markdown fences, no prose outside JSON.\
"""

_USER_TEMPLATE = """\
CONTEXT (retrieved from medical literature):
{context}

QUERY: What are the interactions between {drug_a} and {drug_b}?
{patient_note}

Respond with ONLY this JSON schema (all fields required):
{{
  "severity": "<MAJOR|MODERATE|MINOR|NONE>",
  "summary": "<2-3 sentence plain-language summary>",
  "mechanism": "<pharmacokinetic or pharmacodynamic mechanism>",
  "clinical_effect": "<what the patient may experience>",
  "management": "<how to manage this interaction clinically>",
  "recommendations": ["<specific actionable step>"],
  "sources": ["<document title or URI cited>"],
  "disclaimer": "<must state: final clinical decisions require a licensed pharmacist>"
}}\
"""

# Fallback response when LLM cannot be reached
_UNKNOWN_RESPONSE_TEMPLATE = InteractionResponse(
    drug_a="",
    drug_b="",
    severity=SeverityLevel.NONE,
    summary="Insufficient context to determine interaction. Please consult a licensed pharmacist.",
    mechanism="Unknown",
    clinical_effect="Unknown",
    management="Consult a clinical pharmacist or prescribing physician.",
    recommendations=["Seek professional pharmacist advice before co-administering these medications."],
    sources=[],
    disclaimer=(
        "This AI-generated analysis is for informational purposes only. "
        "Final clinical decisions must be made by a licensed pharmacist or physician."
    ),
    citations=[],
)


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------

class BedrockGenerator:
    """Calls Amazon Bedrock Claude and parses the structured JSON response."""

    _MODEL_ID = "us.anthropic.claude-sonnet-4-6"   # cross-region inference profile

    def __init__(self) -> None:
        self._client = boto3.client("bedrock-runtime", region_name=settings.aws_region)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate(
        self,
        drug_a: str,
        drug_b: str,
        chunks: list[RetrievedChunk],
        patient_context: str | None = None,
    ) -> tuple[InteractionResponse, str]:
        """
        Call Claude with retrieved context and return a typed InteractionResponse.

        Returns
        -------
        (InteractionResponse, raw_llm_text)
        """
        context_block = self._build_context(chunks)
        no_context = not chunks

        user_message = _USER_TEMPLATE.format(
            context=context_block,
            drug_a=drug_a,
            drug_b=drug_b,
            patient_note=f"Additional patient context: {patient_context}" if patient_context else "",
        )

        try:
            raw_text = self._invoke_claude(user_message)
        except ClientError as exc:
            error_code = exc.response["Error"]["Code"]
            logger.error("Bedrock ClientError [%s]: %s", error_code, exc)
            if error_code in ("ThrottlingException", "ServiceUnavailableException"):
                raise TimeoutError(f"Bedrock temporarily unavailable: {error_code}") from exc
            raise

        parsed = self._parse_response(raw_text)
        response = self._build_response(drug_a, drug_b, parsed, chunks, no_context)
        return response, raw_text

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _build_context(self, chunks: list[RetrievedChunk]) -> str:
        if not chunks:
            return "No relevant context found in the knowledge base for this drug pair."
        parts = []
        for i, c in enumerate(chunks, 1):
            page = f", page {c.page_number}" if c.page_number else ""
            parts.append(
                f"[{i}] Source: {c.source}{page} | Drug: {c.drug_name} | Score: {c.similarity_score:.3f}\n"
                f"{c.chunk_text}"
            )
        return "\n\n".join(parts)

    def _invoke_claude(self, user_message: str) -> str:
        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 1536,
            "temperature": 0.0,   # deterministic for clinical use
            "system": _SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": user_message}],
        })
        response = self._client.invoke_model(
            modelId=self._MODEL_ID,
            contentType="application/json",
            accept="application/json",
            body=body,
        )
        data = json.loads(response["body"].read())
        return data["content"][0]["text"]

    def _parse_response(self, text: str) -> dict:
        """Extract JSON from the LLM reply, stripping any stray markdown."""
        # Strip ```json ... ``` fences if Claude slips one in
        clean = re.sub(r"```(?:json)?|```", "", text).strip()
        try:
            return json.loads(clean)
        except json.JSONDecodeError as exc:
            logger.error("JSON parse failed. Raw text: %s", text[:500])
            raise ValueError(f"LLM returned non-JSON response: {exc}") from exc

    def _build_response(
        self,
        drug_a: str,
        drug_b: str,
        parsed: dict,
        chunks: list[RetrievedChunk],
        no_context: bool,
    ) -> InteractionResponse:
        # Normalise severity — LLM sometimes returns lowercase
        raw_severity = parsed.get("severity", "NONE").upper()
        try:
            severity = SeverityLevel(raw_severity)
        except ValueError:
            logger.warning("Unrecognised severity '%s', defaulting to NONE", raw_severity)
            severity = SeverityLevel.NONE

        # Always enforce disclaimer regardless of what LLM wrote
        disclaimer = (
            "⚠️ This AI-generated analysis is for informational purposes only. "
            "Final clinical decisions require review by a licensed pharmacist or physician."
        )

        # Warn if the model had no evidence to work with
        summary = parsed.get("summary", "")
        if no_context and "insufficient" not in summary.lower():
            summary = "⚠️ No supporting literature was found in the knowledge base. " + summary

        citations = [
            SourceCitation(
                title=c.source,
                source=c.source,
                page=c.page_number,
                relevance_score=round(c.similarity_score, 4),
            )
            for c in chunks
        ]

        return InteractionResponse(
            drug_a=drug_a,
            drug_b=drug_b,
            severity=severity,
            summary=summary,
            mechanism=parsed.get("mechanism", "Not specified"),
            clinical_effect=parsed.get("clinical_effect", "Not specified"),
            management=parsed.get("management", "Consult a pharmacist"),
            recommendations=parsed.get("recommendations", []),
            sources=parsed.get("sources", [c.source for c in chunks]),
            disclaimer=disclaimer,
            citations=citations,
        )


generator = BedrockGenerator()
