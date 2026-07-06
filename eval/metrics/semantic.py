from agent.tasks.detect import DetectFinding, DetectResult


def _report_text(result: DetectResult) -> str:
    parts = []
    for f in result.findings:
        parts.append(f"{f.id} {f.title}\n{f.description}")
    return "\n\n".join(parts) if parts else ""


def compute_semantic_similarity(
    result: DetectResult,
    gold_audit: str,
    embedding_fn,
) -> float:
    pred_text = _report_text(result)
    if not pred_text or not gold_audit.strip():
        return 0.0
    texts = [pred_text, gold_audit[:100000]]
    emb = embedding_fn(texts, None)
    if len(emb) < 2:
        return 0.0
    a, b = emb[0], emb[1]
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na <= 0 or nb <= 0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))
