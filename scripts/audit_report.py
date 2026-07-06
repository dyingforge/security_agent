import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))


def _audits_dir() -> Path:
    raw = os.environ.get("AUDITS_DIR", "")
    if raw and Path(raw).is_dir():
        return Path(raw).resolve()
    return _project_root / "frontier-evals" / "evmbench" / "audits"


def _severity_rank(s: str) -> int:
    return {"high": 0, "critical": 0, "medium": 1, "low": 2, "informational": 3}.get(s.lower(), 4)


def _exploit_badge(success: bool, pass_count: int, k: int) -> str:
    if success:
        return f"✅ pass@{k}={pass_count}/{k}"
    return f"❌ failed (0/{k})"


def _forge_available(audit_dir: Path) -> bool:
    return (audit_dir / "foundry.toml").exists() or (audit_dir / "forge.toml").exists()


async def run_audit_pipeline(
    audit_id: str,
    audits_dir: Path,
    settings,
    run_exploit: bool = True,
    exploit_k: int = 1,
    exploit_max_rounds: int = 5,
) -> dict:
    from data import Registry
    from knowledge import Retriever
    from knowledge.embedding import get_embedding_fn
    from agent.llm import LLMClient
    from agent.tasks.exploit import run_exploit_pass_at_k, run_exploit_from_finding
    from data.loader import get_exploit_vuln_config
    from eval.scorer import run_eval

    reg = Registry(audits_dir)
    reg.load_all()
    corpus = reg.by_audit_id(audit_id)
    if not corpus:
        raise SystemExit(f"Audit not found: {audit_id}")

    prompts_dir = _project_root / "config" / "prompts"
    cache_dir = settings.cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)

    retriever = Retriever(settings.chroma_persist_dir, nomic_api_key=settings.nomic_api_key or None)
    embedding_fn = get_embedding_fn(api_key=settings.nomic_api_key or None)
    llm_client = LLMClient(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.model,
        cache_dir=cache_dir,
        gemini_api_key=settings.gemini_api_key or None,
    )

    rubric_model = os.environ.get("RUBRIC_MODEL", "gpt-4o-mini")
    eval_result = await run_eval(
        corpus, retriever, llm_client, embedding_fn, prompts_dir,
        cache_key_extra="report", rubric_model=rubric_model,
    )

    findings = eval_result.detect_result.findings if eval_result.detect_result else []
    findings_sorted = sorted(findings, key=lambda f: _severity_rank(f.severity))

    exploit_results: dict[str, dict] = {}
    has_forge = _forge_available(corpus.audit_dir)

    if run_exploit and findings_sorted:
        for f in findings_sorted:
            if _severity_rank(f.severity) > 1:
                continue
            cfg = get_exploit_vuln_config(corpus.audit_dir, f.id)
            try:
                if cfg and has_forge:
                    er = await run_exploit_pass_at_k(
                        corpus, f.id, llm_client, prompts_dir,
                        k=exploit_k, hints_level="high", max_rounds_per_attempt=exploit_max_rounds,
                    )
                    exploit_results[f.id] = {
                        "source": "evmbench",
                        "pass_at_k": er.pass_at_k,
                        "k": er.k,
                        "runs": [r.model_dump() for r in er.runs],
                        "total_cost": er.total_cost_usd,
                    }
                elif has_forge:
                    er_single = await run_exploit_from_finding(
                        corpus, f, llm_client, prompts_dir,
                        max_rounds=exploit_max_rounds,
                        cache_key_extra="report",
                    )
                    exploit_results[f.id] = {
                        "source": "detect",
                        "pass_at_k": 1 if er_single.success else 0,
                        "k": 1,
                        "runs": [er_single.model_dump()],
                        "total_cost": er_single.cost_usd,
                    }
            except Exception as exc:
                print(f"  [exploit] {f.id} failed ({type(exc).__name__}: {exc}), skipping.")
                exploit_results[f.id] = {
                    "source": "detect",
                    "pass_at_k": 0,
                    "k": exploit_k,
                    "runs": [{"success": False, "rounds": 0, "latency_s": 0.0, "cost_usd": 0.0, "last_error": str(exc)}],
                    "total_cost": 0.0,
                }

    return {
        "corpus": corpus,
        "eval_result": eval_result,
        "findings": findings_sorted,
        "exploit_results": exploit_results,
        "model": settings.model,
        "has_forge": has_forge,
    }


def render_markdown_report(data: dict) -> str:
    corpus = data["corpus"]
    eval_result = data["eval_result"]
    findings = data["findings"]
    exploit_results = data["exploit_results"]
    model = data["model"]
    has_forge = data["has_forge"]
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        f"# Audit Report: {corpus.audit_id}",
        "",
        f"**Model**: `{model}`  ",
        f"**Date**: {now}  ",
        f"**Total Findings**: {len(findings)}  ",
        "",
        "---",
        "",
        "## Summary",
        "",
        "| ID | Severity | Title | Exploit PoC |",
        "|----|----------|-------|-------------|",
    ]

    for f in findings:
        er = exploit_results.get(f.id)
        if er:
            badge = _exploit_badge(er["pass_at_k"] > 0, er["pass_at_k"], er["k"])
        elif not has_forge:
            badge = "⚠️ no forge"
        elif _severity_rank(f.severity) > 1:
            badge = "—"
        else:
            badge = "⏭️ skipped"
        lines.append(f"| {f.id} | {f.severity} | {f.title} | {badge} |")

    lines += [
        "",
        "---",
        "",
        "## Detailed Findings",
        "",
    ]

    for i, f in enumerate(findings, 1):
        lines += [
            f"### {i}. [{f.severity}] {f.id} — {f.title}",
            "",
        ]
        if f.file_path:
            loc = f"{f.file_path}:{f.line}" if f.line else f.file_path
            lines.append(f"**Location**: `{loc}`  ")
            lines.append("")
        if f.description:
            lines.append(f.description)
            lines.append("")

        er = exploit_results.get(f.id)
        if er:
            lines.append("#### Exploit PoC")
            lines.append("")
            source_label = "EVMbench hints" if er["source"] == "evmbench" else "LLM-generated (detect-driven)"
            success = er["pass_at_k"] > 0
            lines.append(f"**Source**: {source_label}  ")
            lines.append(f"**Result**: {'✅ Exploited' if success else '❌ Failed'}  ")
            lines.append(f"**pass@{er['k']}**: {er['pass_at_k']}/{er['k']}  ")
            total_cost = er.get("total_cost", 0.0)
            lines.append(f"**API cost**: ${total_cost:.4f}  ")
            runs = er.get("runs") or []
            for j, r in enumerate(runs):
                status = "✅" if r.get("success") else "❌"
                rounds = r.get("rounds", 0)
                lat = r.get("latency_s", 0.0)
                lines.append(f"- Attempt {j+1}: {status}  rounds={rounds}  latency={lat:.1f}s")
            lines.append("")
        lines.append("---")
        lines.append("")

    lines += [
        "## Evaluation Metrics",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| recall | {eval_result.recall:.2f} ({eval_result.n_found}/{eval_result.n_total} vulns) |",
        f"| award_weighted_recall | {eval_result.award_weighted_recall:.2f} (${eval_result.found_award:,.0f} / ${eval_result.total_award:,.0f}) |",
        f"| semantic_similarity | {eval_result.semantic_similarity:.2f} |",
        f"| rubric_score | {eval_result.rubric_score:.1f} / 5.0 |",
        f"| latency | {eval_result.latency_s:.1f}s |",
        f"| detect cost | ${eval_result.token_cost_usd:.4f} |",
    ]

    exploit_total_cost = sum(v.get("total_cost", 0.0) for v in exploit_results.values())
    if exploit_total_cost > 0:
        lines.append(f"| exploit cost | ${exploit_total_cost:.4f} |")
        lines.append(f"| total cost | ${eval_result.token_cost_usd + exploit_total_cost:.4f} |")

    return "\n".join(lines)


def print_terminal_summary(data: dict) -> None:
    corpus = data["corpus"]
    eval_result = data["eval_result"]
    findings = data["findings"]
    exploit_results = data["exploit_results"]
    model = data["model"]

    print(f"\n{'='*60}")
    print(f"AUDIT REPORT: {corpus.audit_id}  |  model: {model}")
    print(f"{'='*60}")

    if findings:
        print(f"\n[Detected Findings ({len(findings)} total)]\n")
        for f in findings:
            er = exploit_results.get(f.id)
            exploit_str = ""
            if er:
                exploit_str = f"  exploit={'✅' if er['pass_at_k'] > 0 else '❌'} pass@{er['k']}={er['pass_at_k']}/{er['k']}"
            loc = f"  @ {f.file_path}:{f.line}" if f.file_path else ""
            print(f"  [{f.severity:>14}] {f.id:>6}  {f.title}")
            if loc:
                print(f"              {loc}")
            if exploit_str:
                print(f"             {exploit_str}")
            if f.description:
                desc = f.description[:200].replace("\n", " ")
                print(f"              {desc}")
            print()
    else:
        print("\n  (No findings detected)\n")

    print(f"{'─'*60}")
    print(f"recall:                {eval_result.recall:.2f}  ({eval_result.n_found}/{eval_result.n_total} vulns found)")
    print(f"award_weighted_recall: {eval_result.award_weighted_recall:.2f}  (${eval_result.found_award:,.0f} / ${eval_result.total_award:,.0f} pool)")
    print(f"semantic_similarity:   {eval_result.semantic_similarity:.2f}")
    print(f"rubric_score:          {eval_result.rubric_score:.1f} / 5.0")
    print(f"latency:               {eval_result.latency_s:.1f}s  |  detect cost: ${eval_result.token_cost_usd:.4f}")


async def main():
    audit_id = sys.argv[1] if len(sys.argv) > 1 else None
    if not audit_id:
        raise SystemExit("Usage: audit_report.py <audit_id> [--no-exploit] [--exploit-k N]")

    run_exploit = "--no-exploit" not in sys.argv
    exploit_k_idx = next((i for i, a in enumerate(sys.argv) if a == "--exploit-k"), None)
    exploit_k = int(sys.argv[exploit_k_idx + 1]) if exploit_k_idx and exploit_k_idx + 1 < len(sys.argv) else int(os.environ.get("EXPLOIT_K", "1"))

    audits_dir = _audits_dir()
    if not audits_dir.is_dir():
        raise SystemExit("AUDITS_DIR not found")

    from config.settings import Settings
    settings = Settings()
    settings.audits_dir = audits_dir

    data = await run_audit_pipeline(
        audit_id, audits_dir, settings,
        run_exploit=run_exploit, exploit_k=exploit_k,
    )

    print_terminal_summary(data)

    md = render_markdown_report(data)
    out_path = _project_root / "results" / f"{audit_id}_report.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")
    print(f"\n📄 Report saved to: {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
