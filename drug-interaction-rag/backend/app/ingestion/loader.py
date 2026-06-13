"""Document loaders for the three supported drug data source formats.

Loaders
-------
- DrugBankCSVLoader   — DrugBank drug-drug interaction CSV export
- FDALabelPDFLoader   — FDA structured product label PDFs (section-aware)
- JSONKnowledgeBaseLoader — Custom JSON knowledge base

All loaders return list[RawDocument] with a standardised metadata dict.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Shared data model
# ---------------------------------------------------------------------------

@dataclass
class RawDocument:
    """A single logical unit of source text before chunking."""
    text: str
    source: str                        # filename or URI
    page: int | None = None
    doc_type: str = "generic"          # "drugbank_csv" | "fda_pdf" | "json_kb" | "generic"
    metadata: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# FDA PDF section headers — used to detect section boundaries
# ---------------------------------------------------------------------------

_FDA_SECTION_PATTERNS = [
    (re.compile(r"^\s*\d+\s+DRUG INTERACTIONS", re.I),        "DRUG INTERACTIONS"),
    (re.compile(r"^\s*\d+\s+WARNINGS AND PRECAUTIONS", re.I), "WARNINGS AND PRECAUTIONS"),
    (re.compile(r"^\s*\d+\s+CONTRAINDICATIONS", re.I),        "CONTRAINDICATIONS"),
    (re.compile(r"^\s*\d+\s+CLINICAL PHARMACOLOGY", re.I),    "CLINICAL PHARMACOLOGY"),
    (re.compile(r"^\s*\d+\s+INDICATIONS AND USAGE", re.I),    "INDICATIONS AND USAGE"),
    (re.compile(r"^\s*\d+\s+DOSAGE AND ADMINISTRATION", re.I),"DOSAGE AND ADMINISTRATION"),
    (re.compile(r"^\s*\d+\s+ADVERSE REACTIONS", re.I),        "ADVERSE REACTIONS"),
    (re.compile(r"^\s*\d+\s+OVERDOSAGE", re.I),               "OVERDOSAGE"),
]

_SEVERITY_PATTERNS = {
    "MAJOR":    re.compile(r"\b(major|life.threatening|contraindicated|fatal|severe)\b", re.I),
    "MODERATE": re.compile(r"\b(moderate|significant|caution|monitor closely)\b", re.I),
    "MINOR":    re.compile(r"\b(minor|minimal|slight|low risk)\b", re.I),
}


def _detect_severity(text: str) -> str:
    for level, pattern in _SEVERITY_PATTERNS.items():
        if pattern.search(text):
            return level
    return "NONE"


def _detect_fda_section(line: str) -> str | None:
    for pattern, section_name in _FDA_SECTION_PATTERNS:
        if pattern.match(line):
            return section_name
    return None


# ---------------------------------------------------------------------------
# DrugBank CSV Loader
# ---------------------------------------------------------------------------

# Expected DrugBank interaction export columns (normalised to lowercase)
_DRUGBANK_COL_ALIASES = {
    "drug1":       ["drug1", "drug_a", "subject_drug_name", "drug 1"],
    "drug2":       ["drug2", "drug_b", "affected_drug_name", "drug 2"],
    "description": ["description", "interaction_description", "extended_description", "text"],
    "severity":    ["severity", "risk_rating", "interaction_severity"],
}


def _resolve_col(header: list[str], aliases: list[str]) -> str | None:
    header_lower = [h.lower().strip() for h in header]
    for alias in aliases:
        if alias in header_lower:
            return header[header_lower.index(alias)]
    return None


class DrugBankCSVLoader:
    """
    Loads a DrugBank drug-drug interaction CSV.

    Each row becomes one RawDocument so the chunker can apply the
    'one chunk per drug pair' strategy without re-splitting.
    """

    def load(self, path: Path) -> list[RawDocument]:
        docs: list[RawDocument] = []
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames is None:
                logger.warning("Empty CSV: %s", path.name)
                return docs

            header = list(reader.fieldnames)
            col_drug1 = _resolve_col(header, _DRUGBANK_COL_ALIASES["drug1"])
            col_drug2 = _resolve_col(header, _DRUGBANK_COL_ALIASES["drug2"])
            col_desc  = _resolve_col(header, _DRUGBANK_COL_ALIASES["description"])
            col_sev   = _resolve_col(header, _DRUGBANK_COL_ALIASES["severity"])

            if not col_desc:
                logger.error(
                    "Cannot find a description column in %s. "
                    "Available: %s", path.name, header
                )
                return docs

            for row in reader:
                description = (row.get(col_desc) or "").strip()
                if not description:
                    continue

                drug1    = (row.get(col_drug1) or "unknown").strip() if col_drug1 else "unknown"
                drug2    = (row.get(col_drug2) or "unknown").strip() if col_drug2 else "unknown"
                severity = (row.get(col_sev) or "").strip().upper() if col_sev else ""
                if severity not in ("MAJOR", "MODERATE", "MINOR", "NONE"):
                    severity = _detect_severity(description)

                text = (
                    f"Drug interaction: {drug1} and {drug2}\n"
                    f"Severity: {severity}\n"
                    f"Description: {description}"
                )
                docs.append(
                    RawDocument(
                        text=text,
                        source=path.name,
                        doc_type="drugbank_csv",
                        metadata={
                            "drug_names": [drug1, drug2],
                            "source": path.name,
                            "section": "DRUG INTERACTIONS",
                            "severity_hint": severity,
                            "raw_row": {k: v for k, v in row.items()},
                        },
                    )
                )

        logger.info("DrugBank CSV — loaded %d interactions from %s", len(docs), path.name)
        return docs


# ---------------------------------------------------------------------------
# FDA Label PDF Loader
# ---------------------------------------------------------------------------

class FDALabelPDFLoader:
    """
    Loads an FDA Structured Product Label PDF.

    Extracts text page-by-page, tracks which FDA section each paragraph
    belongs to, and emits one RawDocument per (page × section) block.
    Prioritises the 'DRUG INTERACTIONS' and 'WARNINGS' sections.
    """

    # Only ingest these sections to keep the index focused
    PRIORITY_SECTIONS = {
        "DRUG INTERACTIONS",
        "WARNINGS AND PRECAUTIONS",
        "CONTRAINDICATIONS",
        "CLINICAL PHARMACOLOGY",
    }

    def load(self, path: Path, all_sections: bool = False) -> list[RawDocument]:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        docs: list[RawDocument] = []
        current_section = "GENERAL"

        for page_num, page in enumerate(reader.pages, 1):
            raw_text = page.extract_text() or ""
            if not raw_text.strip():
                continue

            lines = raw_text.splitlines()
            section_blocks: dict[str, list[str]] = {}
            current_block_section = current_section
            block_lines: list[str] = []

            for line in lines:
                detected = _detect_fda_section(line)
                if detected:
                    # Save current block
                    if block_lines:
                        section_blocks.setdefault(current_block_section, []).extend(block_lines)
                    current_block_section = detected
                    current_section = detected
                    block_lines = []
                else:
                    block_lines.append(line)

            if block_lines:
                section_blocks.setdefault(current_block_section, []).extend(block_lines)

            for section, lines_list in section_blocks.items():
                if not all_sections and section not in self.PRIORITY_SECTIONS:
                    continue
                text = "\n".join(lines_list).strip()
                if len(text) < 50:   # skip near-empty blocks
                    continue
                # Extract any drug names mentioned (simple CAPITALISED WORD heuristic)
                drug_names = re.findall(r"\b[A-Z][a-z]+(?:\s[A-Z][a-z]+)?\b", text)
                severity = _detect_severity(text)
                docs.append(
                    RawDocument(
                        text=text,
                        source=path.name,
                        page=page_num,
                        doc_type="fda_pdf",
                        metadata={
                            "drug_names": list(dict.fromkeys(drug_names[:10])),  # dedupe, cap at 10
                            "source": path.name,
                            "section": section,
                            "severity_hint": severity,
                        },
                    )
                )

        logger.info("FDA PDF — loaded %d section blocks from %s", len(docs), path.name)
        return docs


# ---------------------------------------------------------------------------
# JSON Knowledge Base Loader
# ---------------------------------------------------------------------------

# Supported JSON structures:
#  1. List of interaction objects: [{drug_a, drug_b, text/description, severity?, section?}]
#  2. Dict with a top-level "interactions" key holding the above list
#  3. Single interaction object

class JSONKnowledgeBaseLoader:
    """
    Loads a custom JSON knowledge base.

    Flexible schema — resolves common key name variations.
    """

    _TEXT_KEYS   = ["text", "description", "interaction_description", "content", "body"]
    _DRUG_A_KEYS = ["drug_a", "drug1", "subject_drug", "primary_drug"]
    _DRUG_B_KEYS = ["drug_b", "drug2", "affected_drug", "secondary_drug"]
    _SEV_KEYS    = ["severity", "risk_rating", "severity_level"]
    _SEC_KEYS    = ["section", "category", "type"]

    def load(self, path: Path) -> list[RawDocument]:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)

        if isinstance(data, dict) and "interactions" in data:
            items = data["interactions"]
        elif isinstance(data, list):
            items = data
        else:
            items = [data]

        docs: list[RawDocument] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            text = self._resolve(item, self._TEXT_KEYS)
            if not text:
                continue

            drug_a   = self._resolve(item, self._DRUG_A_KEYS) or "unknown"
            drug_b   = self._resolve(item, self._DRUG_B_KEYS) or "unknown"
            severity = (self._resolve(item, self._SEV_KEYS) or "").upper()
            if severity not in ("MAJOR", "MODERATE", "MINOR", "NONE"):
                severity = _detect_severity(text)
            section  = self._resolve(item, self._SEC_KEYS) or "DRUG INTERACTIONS"

            docs.append(
                RawDocument(
                    text=text,
                    source=path.name,
                    doc_type="json_kb",
                    metadata={
                        "drug_names": [drug_a, drug_b],
                        "source": path.name,
                        "section": section,
                        "severity_hint": severity,
                    },
                )
            )

        logger.info("JSON KB — loaded %d items from %s", len(docs), path.name)
        return docs

    @staticmethod
    def _resolve(item: dict, keys: list[str]) -> str:
        for k in keys:
            v = item.get(k)
            if v and isinstance(v, str):
                return v.strip()
        return ""


# ---------------------------------------------------------------------------
# Directory loader — dispatches by file type
# ---------------------------------------------------------------------------

def load_directory(directory: str | Path) -> list[RawDocument]:
    """
    Walk *directory* and dispatch each file to the correct typed loader.

    Supported extensions: .csv → DrugBank, .pdf → FDA label, .json → custom KB
    """
    directory = Path(directory)
    if not directory.exists():
        logger.error("Data directory does not exist: %s", directory)
        return []

    csv_loader  = DrugBankCSVLoader()
    pdf_loader  = FDALabelPDFLoader()
    json_loader = JSONKnowledgeBaseLoader()

    dispatch = {
        ".csv":  csv_loader.load,
        ".pdf":  pdf_loader.load,
        ".json": json_loader.load,
    }

    docs: list[RawDocument] = []
    for path in sorted(directory.iterdir()):
        loader_fn = dispatch.get(path.suffix.lower())
        if loader_fn:
            docs.extend(loader_fn(path))
        else:
            logger.debug("Skipping unsupported file: %s", path.name)

    logger.info("Total documents loaded from %s: %d", directory, len(docs))
    return docs
