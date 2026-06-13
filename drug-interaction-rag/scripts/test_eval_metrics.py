"""Unit tests for evaluate_rag.py metric functions.

Run with:
    pytest scripts/test_eval_metrics.py -v

No AWS credentials required — all functions under test are pure Python.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

# Import pure functions only — avoids triggering boto3 at module load
from evaluate_rag import (
    EvalReport,
    CaseResult,
    _is_relevant,
    _retrieval_metrics,
    _severity_score,
    _badge_color,
    _badge_url,
    _nan_safe,
    _NAN,
    GROUND_TRUTH,
)


# ── Fake RetrievedChunk ──────────────────────────────────────────────────────

@dataclass
class FakeChunk:
    chunk_text: str
    similarity_score: float = 0.9
    source: str = "test"
    page_number: int | None = None
    drug_name: str = "test_drug"


# ─────────────────────────────────────────────────────────────────────────────
# _is_relevant
# ─────────────────────────────────────────────────────────────────────────────

class TestIsRelevant:
    KEYWORDS = ["bleeding", "anticoagulant", "platelet", "INR", "haemorrhage"]

    def test_relevant_when_two_keywords_match(self):
        text = "This study shows bleeding risk increases with anticoagulant therapy."
        assert _is_relevant(text, self.KEYWORDS) is True

    def test_not_relevant_when_one_keyword_match(self):
        text = "Only bleeding was mentioned once in this document."
        assert _is_relevant(text, self.KEYWORDS) is False

    def test_case_insensitive_matching(self):
        text = "BLEEDING risk rises with ANTICOAGULANT use."
        assert _is_relevant(text, self.KEYWORDS) is True

    def test_empty_text_not_relevant(self):
        assert _is_relevant("", self.KEYWORDS) is False

    def test_empty_keywords_never_relevant(self):
        # 0 hits < 2 threshold
        assert _is_relevant("warfarin aspirin interaction", []) is False

    def test_all_keywords_match(self):
        text = "bleeding anticoagulant platelet INR haemorrhage"
        assert _is_relevant(text, self.KEYWORDS) is True


# ─────────────────────────────────────────────────────────────────────────────
# _retrieval_metrics
# ─────────────────────────────────────────────────────────────────────────────

class TestRetrievalMetrics:
    KEYWORDS = ["CYP3A4", "rhabdomyolysis", "myopathy", "statin", "macrolide"]

    def _chunk(self, text: str) -> FakeChunk:
        return FakeChunk(chunk_text=text)

    def test_empty_chunks_returns_zeros(self):
        p, r, mrr = _retrieval_metrics([], self.KEYWORDS, top_k=5)
        assert p == r == mrr == 0.0

    def test_perfect_retrieval(self):
        chunks = [
            self._chunk("CYP3A4 inhibition causes rhabdomyolysis and myopathy with statin macrolide"),
        ]
        p, r, mrr = _retrieval_metrics(chunks, self.KEYWORDS, top_k=5)
        assert p == 1.0          # 1/1 retrieved are relevant
        assert mrr == 1.0        # first chunk is relevant → rank 1 → RR = 1.0
        assert r > 0.0

    def test_no_relevant_chunks(self):
        chunks = [self._chunk("This text has nothing to do with the topic at all.")]
        p, r, mrr = _retrieval_metrics(chunks, self.KEYWORDS, top_k=5)
        assert p == 0.0
        assert r == 0.0
        assert mrr == 0.0

    def test_mrr_second_position(self):
        chunks = [
            self._chunk("irrelevant text here"),
            self._chunk("CYP3A4 rhabdomyolysis myopathy statin macrolide interaction"),
        ]
        _, _, mrr = _retrieval_metrics(chunks, self.KEYWORDS, top_k=5)
        assert math.isclose(mrr, 0.5, abs_tol=1e-4)   # first relevant at rank 2

    def test_precision_partial(self):
        chunks = [
            self._chunk("CYP3A4 rhabdomyolysis statin macrolide myopathy"),  # relevant
            self._chunk("totally unrelated paragraph"),                         # not relevant
        ]
        p, _, _ = _retrieval_metrics(chunks, self.KEYWORDS, top_k=5)
        assert math.isclose(p, 0.5, abs_tol=1e-4)   # 1 of 2 is relevant

    def test_recall_capped_at_1(self):
        # Even if every chunk is relevant, recall should not exceed 1.0
        chunks = [
            self._chunk("CYP3A4 rhabdomyolysis myopathy statin macrolide"),
            self._chunk("CYP3A4 rhabdomyolysis myopathy statin macrolide copy"),
            self._chunk("CYP3A4 rhabdomyolysis myopathy statin macrolide copy 2"),
        ]
        _, r, _ = _retrieval_metrics(chunks, self.KEYWORDS, top_k=5)
        assert r <= 1.0


# ─────────────────────────────────────────────────────────────────────────────
# _severity_score
# ─────────────────────────────────────────────────────────────────────────────

class TestSeverityScore:
    def test_exact_match_all_levels(self):
        for lvl in ("MAJOR", "MODERATE", "MINOR", "NONE"):
            assert _severity_score(lvl, lvl) == 1.0

    def test_adjacent_credit(self):
        assert _severity_score("MAJOR",    "MODERATE") == 0.5
        assert _severity_score("MODERATE", "MAJOR")    == 0.5
        assert _severity_score("MODERATE", "MINOR")    == 0.5
        assert _severity_score("MINOR",    "NONE")     == 0.5

    def test_non_adjacent_is_zero(self):
        assert _severity_score("MAJOR", "NONE")   == 0.0
        assert _severity_score("MAJOR", "MINOR")  == 0.0
        assert _severity_score("NONE",  "MAJOR")  == 0.0

    def test_unknown_predicted_is_nan(self):
        result = _severity_score("UNKNOWN", "MAJOR")
        assert math.isnan(result)


# ─────────────────────────────────────────────────────────────────────────────
# EvalReport.aggregate
# ─────────────────────────────────────────────────────────────────────────────

def _make_case(**overrides) -> CaseResult:
    defaults = dict(
        drug_a="warfarin", drug_b="aspirin",
        expected_severity="MAJOR", predicted_severity="MAJOR",
        severity_score=1.0,
        context_precision=0.8, context_recall=0.7, reciprocal_rank=1.0,
        faithfulness=0.9, answer_relevance=0.85,
        response_time_ms=500, retrieved_chunks=5, relevant_chunks_retrieved=4,
        error="",
    )
    defaults.update(overrides)
    return CaseResult(**defaults)


class TestEvalReportAggregate:
    def test_basic_aggregation(self):
        report = EvalReport(llm_enabled=True)
        report.cases = [_make_case(), _make_case(context_precision=0.6)]
        report.aggregate()
        assert math.isclose(report.mean_context_precision, 0.7, abs_tol=1e-4)
        assert not math.isnan(report.overall_rag_score)

    def test_errors_excluded_from_mean(self):
        report = EvalReport(llm_enabled=True)
        report.cases = [
            _make_case(context_precision=1.0),
            _make_case(context_precision=0.0, error="timeout"),  # should be excluded
        ]
        report.aggregate()
        assert math.isclose(report.mean_context_precision, 1.0, abs_tol=1e-4)

    def test_nan_metrics_excluded_from_composite(self):
        """In --no-llm mode faithfulness/answer_relevance are NaN;
        composite should still be computed from available metrics."""
        report = EvalReport(llm_enabled=False)
        report.cases = [
            _make_case(faithfulness=_NAN, answer_relevance=_NAN, severity_score=_NAN)
        ]
        report.aggregate()
        # composite uses only precision + recall + mrr (NaN excluded)
        assert not math.isnan(report.overall_rag_score)

    def test_all_errors_gives_nan_score(self):
        report = EvalReport(llm_enabled=True)
        report.cases = [_make_case(error="fail")]
        report.aggregate()
        assert math.isnan(report.overall_rag_score)

    def test_composite_score_in_range(self):
        report = EvalReport(llm_enabled=True)
        report.cases = [_make_case() for _ in range(5)]
        report.aggregate()
        assert 0.0 <= report.overall_rag_score <= 1.0


# ─────────────────────────────────────────────────────────────────────────────
# Badge helpers
# ─────────────────────────────────────────────────────────────────────────────

class TestBadgeHelpers:
    @pytest.mark.parametrize("score,expected_color", [
        (0.90, "brightgreen"),
        (0.75, "green"),
        (0.55, "yellow"),
        (0.40, "orange"),
        (0.20, "red"),
        (_NAN, "lightgrey"),
    ])
    def test_badge_color(self, score, expected_color):
        assert _badge_color(score) == expected_color

    def test_badge_url_contains_score(self):
        url = _badge_url(0.8234)
        assert "0.8234" in url

    def test_badge_url_pending_when_nan(self):
        url = _badge_url(_NAN)
        assert "pending" in url

    def test_nan_safe_converts_nan_to_none(self):
        assert _nan_safe(_NAN) is None

    def test_nan_safe_passes_finite(self):
        assert _nan_safe(0.75) == 0.75


# ─────────────────────────────────────────────────────────────────────────────
# Ground-truth dataset integrity
# ─────────────────────────────────────────────────────────────────────────────

class TestGroundTruthDataset:
    VALID_SEVERITIES = {"MAJOR", "MODERATE", "MINOR", "NONE"}

    def test_dataset_has_20_cases(self):
        assert len(GROUND_TRUTH) == 20

    def test_all_severities_valid(self):
        for gt in GROUND_TRUTH:
            assert gt["expected_severity"] in self.VALID_SEVERITIES, (
                f"Invalid severity '{gt['expected_severity']}' for "
                f"{gt['drug_a']} × {gt['drug_b']}"
            )

    def test_all_entries_have_required_keys(self):
        required = {"drug_a", "drug_b", "expected_severity", "relevant_keywords", "reference_answer"}
        for gt in GROUND_TRUTH:
            missing = required - gt.keys()
            assert not missing, f"Missing keys {missing} in {gt.get('drug_a')} entry"

    def test_no_duplicate_pairs(self):
        pairs = [(gt["drug_a"], gt["drug_b"]) for gt in GROUND_TRUTH]
        assert len(pairs) == len(set(pairs)), "Duplicate drug pairs found in GROUND_TRUTH"

    def test_keywords_are_non_empty_lists(self):
        for gt in GROUND_TRUTH:
            assert isinstance(gt["relevant_keywords"], list) and len(gt["relevant_keywords"]) >= 2, (
                f"Need ≥2 keywords for {gt['drug_a']} × {gt['drug_b']}"
            )

    def test_severity_distribution_is_balanced(self):
        """Ensure the dataset covers all four severity levels."""
        from collections import Counter
        dist = Counter(gt["expected_severity"] for gt in GROUND_TRUTH)
        for level in self.VALID_SEVERITIES:
            assert dist[level] >= 1, f"Severity level {level} not represented in dataset"
