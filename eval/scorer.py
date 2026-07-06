from pathlib import Path

from pydantic import BaseModel

from agent.tasks.detect import DetectResult, run_detect
from data.models import AuditCorpus
from eval.metrics.recall import (
    compute_award_weighted_recall,
    compute_recall,
    match_findings_to_gold,
)
from eval.metrics.rubric import RUBRIC_SYSTEM, RubricScore, rubric_prompt
from eval.metrics.semantic import compute_semantic_similarity


class EvalResult(BaseModel):
    audit_id: str
    recall: float
    award_weighted_recall: float
    semantic_similarity: float
    rubric_score: float
    latency_s: float
    token_cost_usd: float
    n_found: int = 0
    n_total: int = 0
    found_award: float = 0.0
    total_award: float = 0.0
    detect_result: DetectResult | None = None


def _report_text(result: DetectResult) -> str:
    parts = []
    for f in result.findings:
        parts.append(f"### {f.id} {f.title}\nSeverity: {f.severity}\n{f.description}")
    return "\n\n".join(parts) if parts else "(No findings)"


async def run_eval(
    corpus: AuditCorpus,
    retriever,
    llm_client,
    embedding_fn,
    prompts_dir: Path,
    cache_key_extra: str = "",
    rubric_model: str | None = None,
) -> EvalResult:
    result, latency, cost, _ = await run_detect(
        corpus, retriever, llm_client, prompts_dir, cache_key_extra=cache_key_extra
    )
    matched = match_findings_to_gold(result, corpus, embedding_fn=embedding_fn)
    recall = compute_recall(result, corpus, matched)
    award_weighted = compute_award_weighted_recall(corpus, matched)
    semantic = compute_semantic_similarity(result, corpus.gold_audit, embedding_fn)
    n_total = len(corpus.vulnerabilities)
    n_found = len(matched)
    total_award = sum(v.award for v in corpus.vulnerabilities)
    found_award = sum(v.award for v in corpus.vulnerabilities if v.id in matched)

    rubric_score = 0.0
    if rubric_model is None:
        rubric_score = min(5.0, max(1.0, 1.0 + recall * 2 + semantic * 2))
    else:
        submitted = _report_text(result)
        prompt = rubric_prompt(submitted, corpus.gold_audit)
        msgs = [
            {"role": "system", "content": RUBRIC_SYSTEM},
            {"role": "user", "content": prompt},
        ]
        try:
            parsed, _, extra_cost, _ = await llm_client.complete_structured(
                msgs,
                RubricScore,
                cache_key_extra=f"rubric:{corpus.audit_id}:{cache_key_extra}",
                model_override=rubric_model,
            )
            rubric_score = max(1.0, min(5.0, parsed.score))
            cost += extra_cost
        except Exception:
            pass

    return EvalResult(
        audit_id=corpus.audit_id,
        recall=recall,
        award_weighted_recall=award_weighted,
        semantic_similarity=semantic,
        rubric_score=rubric_score,
        latency_s=latency,
        token_cost_usd=cost,
        n_found=n_found,
        n_total=n_total,
        found_award=found_award,
        total_award=total_award,
        detect_result=result,
    )


def format_eval_result(r: EvalResult, model: str = "") -> str:
    lines = [
        f"audit: {r.audit_id}  |  model: {model}  |  task: detect",
        "─" * 50,
        f"recall:                {r.recall:.2f}  ({r.n_found}/{r.n_total} vulns found)",
        f"award_weighted_recall: {r.award_weighted_recall:.2f}  (${r.found_award:,.0f} / ${r.total_award:,.0f} pool)",
        f"semantic_similarity:   {r.semantic_similarity:.2f}",
        f"rubric_score:          {r.rubric_score:.1f} / 5.0",
        f"latency:               {r.latency_s:.1f}s  |  cost: ${r.token_cost_usd:.3f}",
    ]
    return "\n".join(lines)
