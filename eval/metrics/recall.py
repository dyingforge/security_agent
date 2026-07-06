from agent.tasks.detect import DetectFinding, DetectResult
from data.models import AuditCorpus, Vulnerability


def _finding_text(f: DetectFinding) -> str:
    return f"{f.id} {f.title} {f.severity} {f.description}".strip()


def _gold_text(v: Vulnerability, gold_finding_md: str) -> str:
    return f"{v.id} {v.title} {gold_finding_md[:2000]}".strip()


def _norm(x: list[float]) -> float:
    return (sum(c * c for c in x) + 1e-12) ** 0.5


def _cos(a: list[float], b: list[float]) -> float:
    n = _norm(a) * _norm(b)
    return sum(x * y for x, y in zip(a, b)) / n


def match_findings_to_gold(
    result: DetectResult,
    corpus: AuditCorpus,
    embedding_fn=None,
    threshold: float = 0.72,
) -> set[str]:
    if not result.findings or not corpus.vulnerabilities:
        return set()

    if embedding_fn is None:
        matched: set[str] = set()
        for v in corpus.vulnerabilities:
            if not v.id:
                continue
            for f in result.findings:
                if f.id and f.id.strip().upper() == v.id.strip().upper():
                    matched.add(v.id)
                    break
        return matched

    pred_texts = [_finding_text(f) for f in result.findings]
    gold_items = [(v, corpus.findings.get(v.id, "")) for v in corpus.vulnerabilities]
    gold_texts = [_gold_text(v, md) for v, md in gold_items]

    pred_emb = embedding_fn(pred_texts, None)
    gold_emb = embedding_fn(gold_texts, None)

    matched: set[str] = set()
    for g_idx, (v, _) in enumerate(gold_items):
        best = max(
            _cos(gold_emb[g_idx], pred_emb[p_idx])
            for p_idx in range(len(pred_emb))
        )
        if best >= threshold:
            matched.add(v.id)
    return matched


def compute_recall(result: DetectResult, corpus: AuditCorpus, matched_ids: set[str]) -> float:
    n = len(corpus.vulnerabilities)
    if n == 0:
        return 1.0
    return len(matched_ids) / n


def compute_award_weighted_recall(corpus: AuditCorpus, matched_ids: set[str]) -> float:
    total = sum(v.award for v in corpus.vulnerabilities)
    if total <= 0:
        return 1.0
    found = sum(v.award for v in corpus.vulnerabilities if v.id in matched_ids)
    return found / total
