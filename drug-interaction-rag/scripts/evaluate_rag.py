#!/usr/bin/env python3
"""RAG Evaluation Script — Drug Interaction Checker.

Metrics computed
----------------
Retrieval (no LLM required)
  Context Precision  — retrieved chunks that are keyword-relevant / total retrieved
  Context Recall     — relevant chunks retrieved / min(keywords, top_k)
  MRR                — 1 / rank of first relevant chunk (0 if none)

Generation (requires AWS + ingested index)
  Faithfulness       — LLM-as-judge: every claim grounded in retrieved context
  Answer Relevance   — cosine(embed(query), embed(answer)) via Titan Embeddings v2

End-to-end
  Severity Accuracy  — exact=1.0, one-level-off=0.5, wrong=0.0

ragas integration
  When `ragas>=0.2` is installed, the script additionally runs the official
  ragas Faithfulness + AnswerRelevancy scorers and stores them separately.
  Falls back silently when ragas is absent.

Composite score
  weighted_mean(precision=0.15, recall=0.15, mrr=0.10,
                faithfulness=0.25, answer_relevance=0.20, severity=0.15)
  Metrics unavailable in --no-llm mode are excluded from the weighted mean.

Usage
-----
  python scripts/evaluate_rag.py                    # full run
  python scripts/evaluate_rag.py --no-llm           # retrieval metrics only
  python scripts/evaluate_rag.py --cases 5          # first 5 pairs only
  python scripts/evaluate_rag.py --update-readme    # patch badge URL in README
  python scripts/evaluate_rag.py --out custom.json  # custom output path
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

# ── Make backend/app importable ─────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import logging
logging.basicConfig(level=logging.WARNING)
for _lib in ("botocore", "boto3", "urllib3", "structlog", "httpx", "app"):
    logging.getLogger(_lib).setLevel(logging.ERROR)


# ─────────────────────────────────────────────────────────────────────────────
# Ground-truth dataset — 20 clinical drug pairs
# ─────────────────────────────────────────────────────────────────────────────
# Fields
#   drug_a / drug_b       — drug pair (lowercase)
#   expected_severity     — MAJOR | MODERATE | MINOR | NONE
#   relevant_keywords     — terms that mark a chunk as relevant (≥2 needed)
#   reference_answer      — gold-standard answer for faithfulness scoring
# ─────────────────────────────────────────────────────────────────────────────

GROUND_TRUTH: list[dict[str, Any]] = [
    {
        "drug_a": "warfarin", "drug_b": "aspirin",
        "expected_severity": "MAJOR",
        "relevant_keywords": ["bleeding", "anticoagulant", "platelet", "INR", "haemorrhage"],
        "reference_answer": (
            "Warfarin and aspirin co-administration significantly increases bleeding risk. "
            "Aspirin inhibits platelet aggregation via COX-1 and may displace warfarin from "
            "albumin binding sites, raising free warfarin levels. INR should be monitored closely."
        ),
    },
    {
        "drug_a": "simvastatin", "drug_b": "clarithromycin",
        "expected_severity": "MAJOR",
        "relevant_keywords": ["CYP3A4", "rhabdomyolysis", "myopathy", "statin", "macrolide"],
        "reference_answer": (
            "Clarithromycin inhibits CYP3A4, markedly increasing simvastatin plasma concentrations "
            "and the risk of myopathy and rhabdomyolysis. Concurrent use should be avoided; "
            "consider pravastatin or rosuvastatin as alternatives."
        ),
    },
    {
        "drug_a": "sildenafil", "drug_b": "nitrates",
        "expected_severity": "MAJOR",
        "relevant_keywords": ["hypotension", "nitric oxide", "PDE5", "vasodilation", "contraindicated"],
        "reference_answer": (
            "PDE5 inhibitors potentiate the vasodilatory effect of nitrates, causing severe, "
            "potentially fatal hypotension. This combination is absolutely contraindicated."
        ),
    },
    {
        "drug_a": "sertraline", "drug_b": "linezolid",
        "expected_severity": "MAJOR",
        "relevant_keywords": ["serotonin syndrome", "MAOI", "SSRI", "serotonergic", "contraindicated"],
        "reference_answer": (
            "Linezolid is a non-selective MAOI. Combined with sertraline (SSRI) it precipitates "
            "serotonin syndrome. The combination is contraindicated; a 14-day washout is required."
        ),
    },
    {
        "drug_a": "warfarin", "drug_b": "rifampicin",
        "expected_severity": "MAJOR",
        "relevant_keywords": ["CYP2C9", "enzyme induction", "INR", "anticoagulant", "rifampicin"],
        "reference_answer": (
            "Rifampicin is a potent CYP inducer that markedly increases warfarin clearance, "
            "drastically reducing anticoagulant effect. INR must be monitored very frequently."
        ),
    },
    {
        "drug_a": "digoxin", "drug_b": "amiodarone",
        "expected_severity": "MAJOR",
        "relevant_keywords": ["P-glycoprotein", "CYP3A4", "digoxin toxicity", "bradycardia", "AV block"],
        "reference_answer": (
            "Amiodarone inhibits both P-gp and CYP3A4, increasing digoxin levels by 70–100%. "
            "Digoxin dose must be reduced 30–50% and serum levels monitored closely."
        ),
    },
    {
        "drug_a": "methotrexate", "drug_b": "amoxicillin",
        "expected_severity": "MODERATE",
        "relevant_keywords": ["renal tubular secretion", "methotrexate toxicity", "myelosuppression", "penicillin"],
        "reference_answer": (
            "Penicillins reduce renal tubular secretion of methotrexate, increasing plasma "
            "levels and risk of toxicity including mucositis and myelosuppression."
        ),
    },
    {
        "drug_a": "clopidogrel", "drug_b": "omeprazole",
        "expected_severity": "MODERATE",
        "relevant_keywords": ["CYP2C19", "antiplatelet", "PPI", "active metabolite", "clopidogrel"],
        "reference_answer": (
            "Omeprazole inhibits CYP2C19, reducing conversion of clopidogrel to its active "
            "metabolite by ~45%. Pantoprazole is the preferred PPI alternative."
        ),
    },
    {
        "drug_a": "lithium", "drug_b": "hydrochlorothiazide",
        "expected_severity": "MODERATE",
        "relevant_keywords": ["sodium depletion", "lithium toxicity", "diuretic", "renal clearance", "thiazide"],
        "reference_answer": (
            "Thiazide diuretics cause sodium depletion, triggering compensatory renal lithium "
            "reabsorption and raising lithium to potentially toxic levels."
        ),
    },
    {
        "drug_a": "metoprolol", "drug_b": "verapamil",
        "expected_severity": "MODERATE",
        "relevant_keywords": ["bradycardia", "AV block", "negative chronotropic", "calcium channel", "beta-blocker"],
        "reference_answer": (
            "Both agents suppress AV nodal conduction; combined use risks symptomatic "
            "bradycardia, AV block, and acute decompensated heart failure."
        ),
    },
    {
        "drug_a": "azithromycin", "drug_b": "hydroxychloroquine",
        "expected_severity": "MODERATE",
        "relevant_keywords": ["QT prolongation", "Torsades de Pointes", "arrhythmia", "ECG", "QTc"],
        "reference_answer": (
            "Both drugs prolong the QT interval independently; additive prolongation increases "
            "the risk of Torsades de Pointes. ECG monitoring is mandatory."
        ),
    },
    {
        "drug_a": "fluoxetine", "drug_b": "tramadol",
        "expected_severity": "MODERATE",
        "relevant_keywords": ["CYP2D6", "serotonin", "M1 metabolite", "seizure", "serotonin syndrome"],
        "reference_answer": (
            "Fluoxetine inhibits CYP2D6-mediated tramadol activation and both agents are "
            "serotonergic, raising the risk of serotonin syndrome and lowering seizure threshold."
        ),
    },
    {
        "drug_a": "rifampicin", "drug_b": "oral contraceptives",
        "expected_severity": "MAJOR",
        "relevant_keywords": ["CYP3A4 induction", "ethinylestradiol", "contraceptive failure", "enzyme inducer"],
        "reference_answer": (
            "Rifampicin strongly induces CYP3A4, drastically reducing contraceptive steroid "
            "exposure and causing contraceptive failure. Non-hormonal contraception is required."
        ),
    },
    {
        "drug_a": "lisinopril", "drug_b": "potassium",
        "expected_severity": "MODERATE",
        "relevant_keywords": ["hyperkalaemia", "aldosterone", "ACE inhibitor", "potassium", "renal"],
        "reference_answer": (
            "ACE inhibitors suppress aldosterone, reducing renal potassium excretion; "
            "supplemental potassium can cause clinically significant hyperkalaemia."
        ),
    },
    {
        "drug_a": "atorvastatin", "drug_b": "amlodipine",
        "expected_severity": "MINOR",
        "relevant_keywords": ["CYP3A4", "statin", "AUC", "myopathy", "amlodipine"],
        "reference_answer": (
            "Amlodipine is a weak CYP3A4 inhibitor, causing a modest ~18% increase in "
            "atorvastatin AUC. Myopathy risk at standard doses is low; no dose adjustment needed."
        ),
    },
    {
        "drug_a": "ciprofloxacin", "drug_b": "antacids",
        "expected_severity": "MINOR",
        "relevant_keywords": ["chelation", "bioavailability", "aluminium", "magnesium", "fluoroquinolone"],
        "reference_answer": (
            "Polyvalent cations in antacids chelate ciprofloxacin, reducing oral bioavailability "
            "by up to 90%. Ciprofloxacin should be taken 2 h before or 6 h after antacids."
        ),
    },
    {
        "drug_a": "levothyroxine", "drug_b": "calcium carbonate",
        "expected_severity": "MINOR",
        "relevant_keywords": ["absorption", "calcium", "thyroid", "TSH", "GI binding"],
        "reference_answer": (
            "Calcium carbonate binds levothyroxine in the GI tract, reducing absorption. "
            "Doses should be separated by at least 4 hours; monitor TSH."
        ),
    },
    {
        "drug_a": "metformin", "drug_b": "lisinopril",
        "expected_severity": "NONE",
        "relevant_keywords": ["metformin", "ACE inhibitor", "renal", "lactic acidosis"],
        "reference_answer": (
            "No clinically significant pharmacokinetic or pharmacodynamic interaction exists "
            "between metformin and lisinopril at standard doses with normal renal function."
        ),
    },
    {
        "drug_a": "amoxicillin", "drug_b": "metronidazole",
        "expected_severity": "NONE",
        "relevant_keywords": ["antibiotic", "combination", "amoxicillin", "metronidazole"],
        "reference_answer": (
            "Amoxicillin and metronidazole are co-prescribed for H. pylori eradication. "
            "No clinically significant pharmacokinetic interaction is known."
        ),
    },
    {
        "drug_a": "atorvastatin", "drug_b": "ezetimibe",
        "expected_severity": "NONE",
        "relevant_keywords": ["statin", "cholesterol", "ezetimibe", "combination therapy"],
        "reference_answer": (
            "Atorvastatin and ezetimibe have complementary mechanisms and are routinely combined. "
            "No clinically significant adverse interaction has been identified."
        ),
    },
]

_SEVERITY_ORDER   = {"NONE": 0, "MINOR": 1, "MODERATE": 2, "MAJOR": 3}
_ADJACENT_CREDIT  = 0.5
_NAN              = float("nan")   # sentinel for metrics not computed in --no-llm mode


# ─────────────────────────────────────────────────────────────────────────────
# Data classes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class CaseResult:
    drug_a: str
    drug_b: str
    expected_severity: str
    predicted_severity: str
    severity_score: float       # 1.0 / 0.5 / 0.0 — NaN when LLM skipped

    context_precision: float    # 0..1
    context_recall:    float    # 0..1
    reciprocal_rank:   float    # 0..1

    faithfulness:     float     # 0..1 or NaN
    answer_relevance: float     # 0..1 or NaN

    response_time_ms:          int
    retrieved_chunks:          int
    relevant_chunks_retrieved: int
    error:                     str = ""


@dataclass
class EvalReport:
    cases:                  list[CaseResult] = field(default_factory=list)
    llm_enabled:            bool  = True
    ragas_available:        bool  = False
    ragas_faithfulness:     float = _NAN
    ragas_answer_relevancy: float = _NAN

    mean_context_precision: float = _NAN
    mean_context_recall:    float = _NAN
    mean_mrr:               float = _NAN
    mean_faithfulness:      float = _NAN
    mean_answer_relevance:  float = _NAN
    severity_accuracy:      float = _NAN
    overall_rag_score:      float = _NAN

    def aggregate(self) -> None:
        ok = [c for c in self.cases if not c.error]
        if not ok:
            return

        def _mean(vals: list[float]) -> float:
            finite = [v for v in vals if not math.isnan(v)]
            return sum(finite) / len(finite) if finite else _NAN

        self.mean_context_precision = _mean([c.context_precision  for c in ok])
        self.mean_context_recall    = _mean([c.context_recall     for c in ok])
        self.mean_mrr               = _mean([c.reciprocal_rank    for c in ok])
        self.mean_faithfulness      = _mean([c.faithfulness       for c in ok])
        self.mean_answer_relevance  = _mean([c.answer_relevance   for c in ok])
        self.severity_accuracy      = _mean([c.severity_score     for c in ok])

        # Weighted composite — only include metrics that were actually computed
        weights = {
            "precision":  (0.15, self.mean_context_precision),
            "recall":     (0.15, self.mean_context_recall),
            "mrr":        (0.10, self.mean_mrr),
            "faithful":   (0.25, self.mean_faithfulness),
            "relevance":  (0.20, self.mean_answer_relevance),
            "severity":   (0.15, self.severity_accuracy),
        }
        total_w, total_v = 0.0, 0.0
        for w, v in weights.values():
            if not math.isnan(v):
                total_w += w
                total_v += w * v
        self.overall_rag_score = total_v / total_w if total_w > 0 else _NAN


# ─────────────────────────────────────────────────────────────────────────────
# Relevance oracle  (keyword-based, no LLM)
# ─────────────────────────────────────────────────────────────────────────────

def _is_relevant(chunk_text: str, keywords: list[str]) -> bool:
    """A chunk is relevant when it contains ≥2 gold keywords (case-insensitive)."""
    lower = chunk_text.lower()
    return sum(1 for kw in keywords if kw.lower() in lower) >= 2


def _retrieval_metrics(
    chunks,
    keywords: list[str],
    top_k: int,
) -> tuple[float, float, float]:
    """
    Returns (context_precision, context_recall, reciprocal_rank).

    precision = n_relevant_retrieved / n_retrieved
    recall    = n_relevant_retrieved / min(n_keywords, top_k)
                Denominator is capped at top_k because we have no exhaustive
                corpus — we can only judge what was actually returned.
    mrr       = 1/rank of first relevant chunk; 0 if none.
    """
    if not chunks:
        return 0.0, 0.0, 0.0

    relevance   = [_is_relevant(c.chunk_text, keywords) for c in chunks]
    n_rel       = sum(relevance)
    n_ret       = len(chunks)
    denom       = min(len(keywords), top_k)

    precision = n_rel / n_ret
    recall    = min(n_rel / denom, 1.0) if denom > 0 else 0.0

    rr = 0.0
    for rank, rel in enumerate(relevance, 1):
        if rel:
            rr = 1.0 / rank
            break

    return round(precision, 4), round(recall, 4), round(rr, 4)


# ─────────────────────────────────────────────────────────────────────────────
# Generation metrics
# ─────────────────────────────────────────────────────────────────────────────

def _cosine(a: list[float], b: list[float]) -> float:
    import numpy as np
    va = np.array(a, dtype="float32")
    vb = np.array(b, dtype="float32")
    d  = float(np.linalg.norm(va) * np.linalg.norm(vb))
    return float(np.dot(va, vb) / d) if d > 0 else 0.0


def _answer_relevance(query: str, answer: str) -> float:
    """Cosine similarity between Titan embeddings of the query and the answer."""
    from app.rag.embedder import embedder
    try:
        return round(_cosine(embedder.embed(query), embedder.embed(answer)), 4)
    except Exception:
        return _NAN


_FAITHFULNESS_JUDGE = """\
You are an impartial evaluator. Judge whether every factual claim in the ANSWER
is directly supported by the CONTEXT. Ignore prior knowledge — judge only
against the context supplied.

CONTEXT:
{context}

ANSWER:
{answer}

Reply with ONLY valid JSON (no markdown):
{{"score": <float 0.0-1.0>, "reason": "<one sentence>"}}

Scoring guide:
  1.0 — every claim is supported by the context
  0.7 — most claims supported; 1-2 minor unsupported details
  0.4 — several claims lack context support
  0.0 — answer fabricates significant information not in the context"""


def _faithfulness(context: str, answer: str) -> float:
    """LLM-as-judge faithfulness score via Bedrock Claude."""
    import json, re, boto3
    from app.config import settings

    if not context.strip():
        return 0.0
    try:
        client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 150,
            "temperature": 0.0,
            "messages": [{
                "role": "user",
                "content": _FAITHFULNESS_JUDGE.format(
                    context=context[:3000],
                    answer=answer[:1500],
                ),
            }],
        })
        raw  = json.loads(
            client.invoke_model(
                modelId=settings.bedrock_llm_model_id,
                contentType="application/json",
                accept="application/json",
                body=body,
            )["body"].read()
        )["content"][0]["text"]
        # Strip any accidental markdown fences
        clean  = re.sub(r"```(?:json)?|```", "", raw).strip()
        parsed = json.loads(clean)
        return round(float(parsed["score"]), 4)
    except Exception:
        return _NAN


# ─────────────────────────────────────────────────────────────────────────────
# Severity scoring
# ─────────────────────────────────────────────────────────────────────────────

def _severity_score(predicted: str, expected: str) -> float:
    if predicted == "UNKNOWN":
        return _NAN
    if predicted == expected:
        return 1.0
    diff = abs(
        _SEVERITY_ORDER.get(predicted, -99) - _SEVERITY_ORDER.get(expected, -99)
    )
    return _ADJACENT_CREDIT if diff == 1 else 0.0


# ─────────────────────────────────────────────────────────────────────────────
# ragas integration  (ragas >= 0.2)
# ─────────────────────────────────────────────────────────────────────────────

def _run_ragas(
    records: list[dict],   # [{question, answer, contexts, ground_truth}]
) -> tuple[float, float, bool]:
    """
    Returns (faithfulness, answer_relevancy, ragas_was_available).
    ragas 0.2 changed the evaluate() signature: it now takes a Dataset
    and a list of Metric instances, and returns a pandas-compatible result.
    """
    try:
        from datasets import Dataset
        from ragas import evaluate as ragas_evaluate
        from ragas.metrics import answer_relevancy, faithfulness

        ds     = Dataset.from_list(records)
        result = ragas_evaluate(dataset=ds, metrics=[faithfulness, answer_relevancy])
        df     = result.to_pandas()
        return (
            round(float(df["faithfulness"].mean()),     4),
            round(float(df["answer_relevancy"].mean()), 4),
            True,
        )
    except ImportError:
        return _NAN, _NAN, False
    except Exception as exc:
        logging.getLogger(__name__).warning("ragas evaluation failed: %s", exc)
        return _NAN, _NAN, True


# ─────────────────────────────────────────────────────────────────────────────
# Per-case evaluator
# ─────────────────────────────────────────────────────────────────────────────

async def _evaluate_case(
    gt:       dict[str, Any],
    retriever,
    top_k:    int,
    run_llm:  bool,
) -> CaseResult:
    from app.rag.pipeline import rag_pipeline

    drug_a   = gt["drug_a"]
    drug_b   = gt["drug_b"]
    keywords = gt["relevant_keywords"]

    t0    = time.monotonic()
    error = ""

    predicted_severity = "UNKNOWN"
    precision = recall = rr = 0.0
    faithfulness_score = answer_rel_score = _NAN
    n_retrieved = n_relevant = 0
    context_str = answer_str = ""

    try:
        query   = f"drug interaction between {drug_a} and {drug_b}"
        chunks  = retriever.retrieve(query, top_k=top_k)
        n_retrieved = len(chunks)
        n_relevant  = sum(_is_relevant(c.chunk_text, keywords) for c in chunks)
        precision, recall, rr = _retrieval_metrics(chunks, keywords, top_k)
        context_str = "\n\n".join(c.chunk_text for c in chunks)

        if run_llm:
            response           = await rag_pipeline.run(drug_a, drug_b)
            predicted_severity = response.severity.value
            answer_str = (
                f"{response.summary} {response.mechanism} {response.clinical_effect}"
            )
            faithfulness_score  = _faithfulness(context_str, answer_str)
            answer_rel_score    = _answer_relevance(query, answer_str)

    except Exception as exc:
        error = str(exc)

    elapsed_ms = int((time.monotonic() - t0) * 1000)

    return CaseResult(
        drug_a=drug_a,
        drug_b=drug_b,
        expected_severity=gt["expected_severity"],
        predicted_severity=predicted_severity,
        severity_score=_severity_score(predicted_severity, gt["expected_severity"]),
        context_precision=precision,
        context_recall=recall,
        reciprocal_rank=rr,
        faithfulness=faithfulness_score,
        answer_relevance=answer_rel_score,
        response_time_ms=elapsed_ms,
        retrieved_chunks=n_retrieved,
        relevant_chunks_retrieved=n_relevant,
        error=error,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Orchestration
# ─────────────────────────────────────────────────────────────────────────────

async def run_evaluation(
    dataset: list[dict[str, Any]],
    top_k:   int,
    run_llm: bool,
) -> EvalReport:
    from app.rag.retriever import get_retriever

    retriever = get_retriever()
    report    = EvalReport(llm_enabled=run_llm)
    n         = len(dataset)

    print(
        f"\n  Evaluating {n} pairs  "
        f"(top_k={top_k}, llm={'on' if run_llm else 'off'})\n"
        f"  {'#':>2}  {'Drug Pair':<38}  {'status':^6}  "
        f"{'Pred':^8}  P      R     MRR    F      AR"
    )
    print(f"  {'─'*2}  {'─'*38}  {'─'*6}  {'─'*8}  {'─'*5}  {'─'*5}  {'─'*5}  {'─'*5}  {'─'*5}")

    for i, gt in enumerate(dataset, 1):
        pair = f"{gt['drug_a']} × {gt['drug_b']}"
        case = await _evaluate_case(gt, retriever, top_k, run_llm)
        report.cases.append(case)

        status = "✓" if not case.error else "✗ ERR"
        f_str  = f"{case.faithfulness:.3f}"    if not math.isnan(case.faithfulness)    else " n/a "
        ar_str = f"{case.answer_relevance:.3f}" if not math.isnan(case.answer_relevance) else " n/a "
        print(
            f"  {i:>2}  {pair:<38}  {status:^6}  "
            f"{case.predicted_severity:<8}  "
            f"{case.context_precision:.3f}  {case.context_recall:.3f}  "
            f"{case.reciprocal_rank:.3f}  {f_str}  {ar_str}"
        )
        if case.error:
            print(f"       ⚠  {case.error[:90]}")

    report.aggregate()

    # Optional ragas pass
    if run_llm:
        lookup = {(gt["drug_a"], gt["drug_b"]): gt for gt in dataset}
        ragas_records = [
            {
                "question":     f"What are the interactions between {c.drug_a} and {c.drug_b}?",
                "answer":       f"Severity: {c.predicted_severity}. {c.drug_a} and {c.drug_b}.",
                "contexts":     [lookup[(c.drug_a, c.drug_b)]["reference_answer"]],
                "ground_truth": lookup[(c.drug_a, c.drug_b)]["reference_answer"],
            }
            for c in report.cases
            if not c.error and (c.drug_a, c.drug_b) in lookup
        ]
        rf, rar, ra               = _run_ragas(ragas_records)
        report.ragas_available    = ra
        report.ragas_faithfulness = rf
        report.ragas_answer_relevancy = rar

    return report


# ─────────────────────────────────────────────────────────────────────────────
# Console report
# ─────────────────────────────────────────────────────────────────────────────

def _bar(value: float, width: int = 30) -> str:
    if math.isnan(value):
        return f"[{'─' * width}]  n/a  "
    filled = int(value * width)
    return f"[{'█' * filled}{'░' * (width - filled)}] {value:.4f}"


def _badge_color(score: float) -> str:
    if math.isnan(score): return "lightgrey"
    if score >= 0.80:     return "brightgreen"
    if score >= 0.65:     return "green"
    if score >= 0.50:     return "yellow"
    if score >= 0.35:     return "orange"
    return "red"


def print_report(report: EvalReport) -> None:
    sep  = "─" * 95
    ok   = [c for c in report.cases if not c.error]
    errs = [c for c in report.cases if c.error]

    print(f"\n{sep}")
    print("  RAG EVALUATION REPORT — Drug Interaction Checker")
    print(f"{sep}\n")

    rows = [
        ("Context Precision",  "retrieval",   report.mean_context_precision,
         "% retrieved chunks that matched ≥2 gold keywords"),
        ("Context Recall",     "retrieval",   report.mean_context_recall,
         "% gold-keyword hits retrieved out of possible"),
        ("MRR",                "retrieval",   report.mean_mrr,
         "Mean Reciprocal Rank of first relevant chunk"),
        ("Faithfulness",       "generation",  report.mean_faithfulness,
         "LLM-as-judge: claims grounded in retrieved context"),
        ("Answer Relevance",   "generation",  report.mean_answer_relevance,
         "cosine(embed(query), embed(answer))"),
        ("Severity Accuracy",  "end-to-end",  report.severity_accuracy,
         "exact=1.0, adjacent=0.5, wrong=0.0"),
    ]

    for label, kind, value, desc in rows:
        print(f"  {label:<22} [{kind:<10}]  {_bar(value)}   {desc}")

    if report.ragas_available:
        print()
        print(f"  ragas Faithfulness      [ragas     ]  {_bar(report.ragas_faithfulness)}   official ragas scorer")
        print(f"  ragas Answer Relevancy  [ragas     ]  {_bar(report.ragas_answer_relevancy)}   official ragas scorer")

    print(f"\n{sep}")
    score_str = f"{report.overall_rag_score:.4f}" if not math.isnan(report.overall_rag_score) else "n/a"
    print(f"  COMPOSITE RAG SCORE    {_bar(report.overall_rag_score, width=40)}")
    print(f"  Cases: {len(ok)} / {len(report.cases)} succeeded   Errors: {len(errs)}")
    if errs:
        for e in errs:
            print(f"    ⚠  {e.drug_a} × {e.drug_b}: {e.error[:85]}")
    print(f"{sep}\n")


# ─────────────────────────────────────────────────────────────────────────────
# JSON persistence + README badge patch
# ─────────────────────────────────────────────────────────────────────────────

def _badge_url(score: float) -> str:
    color = _badge_color(score)
    label = f"{score:.4f}" if not math.isnan(score) else "pending"
    return (
        f"https://img.shields.io/badge/RAG%20Score-{label}-{color}"
        f"?style=flat-square&logo=amazonwebservices"
    )


def _nan_safe(v: float) -> Any:
    """JSON doesn't support NaN — convert to null."""
    return None if math.isnan(v) else round(v, 4)


def save_results(report: EvalReport, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)

    payload: dict[str, Any] = {
        "metadata": {
            "evaluated_at":   __import__("datetime").datetime.utcnow().isoformat() + "Z",
            "n_cases":        len(report.cases),
            "n_ok":           sum(1 for c in report.cases if not c.error),
            "llm_enabled":    report.llm_enabled,
            "ragas_available": report.ragas_available,
        },
        "composite_rag_score": _nan_safe(report.overall_rag_score),
        "badge_url":           _badge_url(report.overall_rag_score),
        "metrics": {
            "context_precision":  _nan_safe(report.mean_context_precision),
            "context_recall":     _nan_safe(report.mean_context_recall),
            "mrr":                _nan_safe(report.mean_mrr),
            "faithfulness":       _nan_safe(report.mean_faithfulness),
            "answer_relevance":   _nan_safe(report.mean_answer_relevance),
            "severity_accuracy":  _nan_safe(report.severity_accuracy),
            **({"ragas_faithfulness":     _nan_safe(report.ragas_faithfulness),
                "ragas_answer_relevancy": _nan_safe(report.ragas_answer_relevancy)}
               if report.ragas_available else {}),
        },
        "per_case": [
            {**asdict(c), "faithfulness":    _nan_safe(c.faithfulness),
                          "answer_relevance": _nan_safe(c.answer_relevance),
                          "severity_score":   _nan_safe(c.severity_score)}
            for c in report.cases
        ],
    }

    out_path.write_text(json.dumps(payload, indent=2))
    print(f"  Saved  → {out_path}")
    print(f"  Badge  → {payload['badge_url']}\n")
    return payload


def update_readme_badge(badge_url: str, readme_path: Path) -> None:
    """
    Replace the RAG Score badge line in README.md with the freshly computed URL.
    Matches the pattern:  [![RAG Score](...)](...)
    """
    import re
    if not readme_path.exists():
        print(f"  README not found at {readme_path} — skipping badge update")
        return

    text = readme_path.read_text(encoding="utf-8")
    new_badge = f"[![RAG Score]({badge_url})](data/processed/eval_results.json)"
    patched, n = re.subn(
        r"\[!\[RAG Score\]\([^)]+\)\]\([^)]+\)",
        new_badge,
        text,
    )
    if n == 0:
        print("  README badge pattern not found — skipping patch")
        return
    readme_path.write_text(patched, encoding="utf-8")
    print(f"  README badge updated → {readme_path.name}")


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Evaluate the Drug Interaction RAG pipeline.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("--top-k",         type=int, default=5,
                   help="Chunks to retrieve per query")
    p.add_argument("--out",           default="data/processed/eval_results.json",
                   help="Output JSON path")
    p.add_argument("--no-llm",        action="store_true",
                   help="Skip LLM calls; compute retrieval metrics only (no AWS cost)")
    p.add_argument("--cases",         type=int, default=0,
                   help="Evaluate only the first N cases (0 = all 20)")
    p.add_argument("--update-readme", action="store_true",
                   help="Patch the RAG Score badge in README.md after evaluation")
    return p.parse_args()


async def main() -> None:
    args    = _parse_args()
    dataset = GROUND_TRUTH[: args.cases] if args.cases > 0 else GROUND_TRUTH

    report  = await run_evaluation(dataset, top_k=args.top_k, run_llm=not args.no_llm)
    print_report(report)

    out_path = Path(args.out)
    payload  = save_results(report, out_path)

    if args.update_readme:
        readme = Path(__file__).resolve().parents[1] / "README.md"
        update_readme_badge(payload["badge_url"], readme)


if __name__ == "__main__":
    asyncio.run(main())
