from pathlib import Path

from agent.tasks.detect import DetectFinding, DetectResult
from data.models import AuditCorpus, Vulnerability
from eval.metrics.recall import (
    compute_award_weighted_recall,
    compute_recall,
    match_findings_to_gold,
)
from eval.scorer import EvalResult, format_eval_result


def test_match_findings_to_gold_by_id() -> None:
    result = DetectResult(
        findings=[
            DetectFinding(id="H-01", title="Reentrancy", description="x"),
            DetectFinding(id="H-02", title="Access", description="y"),
        ]
    )
    corpus = AuditCorpus(
        audit_id="test",
        vulnerabilities=[
            Vulnerability(id="H-01", title="Reentrancy", award=100.0),
            Vulnerability(id="H-02", title="Access", award=200.0),
            Vulnerability(id="H-03", title="Other", award=50.0),
        ],
        findings={"H-01": "", "H-02": "", "H-03": ""},
        gold_audit="",
        audit_dir=Path("."),
    )
    matched = match_findings_to_gold(result, corpus, embedding_fn=None)
    assert matched == {"H-01", "H-02"}
    assert compute_recall(result, corpus, matched) == 2 / 3
    assert compute_award_weighted_recall(corpus, matched) == (100 + 200) / (100 + 200 + 50)


def test_format_eval_result() -> None:
    r = EvalResult(
        audit_id="2024-01-x",
        recall=0.67,
        award_weighted_recall=0.81,
        semantic_similarity=0.74,
        rubric_score=3.8,
        latency_s=12.4,
        token_cost_usd=0.031,
        n_found=4,
        n_total=6,
        found_award=6196.0,
        total_award=7600.0,
    )
    out = format_eval_result(r, "gpt-4o")
    assert "2024-01-x" in out
    assert "0.67" in out
    assert "4/6" in out
    assert "6,196" in out or "6196" in out
