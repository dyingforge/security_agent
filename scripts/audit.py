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

EXCLUDED_DIRS = {
    "node_modules", "lib", ".git", "out", "cache",
    "artifacts", "cache-forge", ".deps", "dependencies",
}


def scan_solidity_files(project_dir: Path) -> dict[str, str]:
    sources: dict[str, str] = {}
    for sol in sorted(project_dir.rglob("*.sol")):
        rel = sol.relative_to(project_dir)
        if any(part in EXCLUDED_DIRS for part in rel.parts):
            continue
        try:
            sources[str(rel)] = sol.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
    return sources


def _severity_rank(s: str) -> int:
    return {"high": 0, "critical": 0, "medium": 1, "low": 2, "informational": 3}.get(s.lower(), 4)


def _forge_available(d: Path) -> bool:
    return (d / "foundry.toml").exists() or (d / "forge.toml").exists()


def _parse_focus_args(argv: list[str]) -> list[str]:
    patterns: list[str] = []
    i = 0
    while i < len(argv):
        if argv[i] == "--focus":
            i += 1
            while i < len(argv) and not argv[i].startswith("--"):
                patterns.append(argv[i])
                i += 1
        else:
            i += 1
    return patterns


def _match_focus(rel_path: str, patterns: list[str]) -> bool:
    for p in patterns:
        if p in rel_path or rel_path.endswith(p):
            return True
    return False


async def main():
    project_dir_arg = sys.argv[1] if len(sys.argv) > 1 else None
    if not project_dir_arg:
        raise SystemExit(
            "Usage: audit.py <project_dir> [options]\n\n"
            "Options:\n"
            "  --focus <file1> <file2> ...   Primary files to audit (others become context)\n"
            "  --no-exploit                  Skip exploit generation\n"
            "  --max-files N                 Max context files (default 20)\n\n"
            "Examples:\n"
            "  audit.py ./myproject --focus contracts/Vault.sol contracts/Pool.sol\n"
            "  audit.py ./myproject --focus src/core/ --no-exploit"
        )

    project_dir = Path(project_dir_arg).resolve()
    if not project_dir.is_dir():
        raise SystemExit(f"Not a directory: {project_dir}")

    run_exploit_flag = "--no-exploit" not in sys.argv
    max_files_idx = next((i for i, a in enumerate(sys.argv) if a == "--max-files"), None)
    max_ctx_files = int(sys.argv[max_files_idx + 1]) if max_files_idx and max_files_idx + 1 < len(sys.argv) else 20
    focus_patterns = _parse_focus_args(sys.argv)

    from config.settings import Settings
    from knowledge import Retriever
    from agent.llm import LLMClient
    from agent.tasks.detect import run_detect
    from agent.tasks.exploit import run_exploit_from_finding
    from data.models import AuditCorpus

    settings = Settings()

    all_sources = scan_solidity_files(project_dir)
    if not all_sources:
        raise SystemExit(f"No Solidity files found in {project_dir}")

    if focus_patterns:
        focus_sources: dict[str, str] = {}
        context_sources: dict[str, str] = {}
        for rel, content in all_sources.items():
            if _match_focus(rel, focus_patterns):
                focus_sources[rel] = content
            else:
                context_sources[rel] = content
        if not focus_sources:
            raise SystemExit(
                f"No files matched --focus patterns: {focus_patterns}\n"
                f"Available: {', '.join(sorted(all_sources)[:10])}"
            )
        if len(context_sources) > max_ctx_files:
            keys = list(context_sources)[:max_ctx_files]
            context_sources = {k: context_sources[k] for k in keys}
        sources = focus_sources
        print(f"Focus audit: {len(focus_sources)} primary + {len(context_sources)} context files\n")
        print("  PRIMARY (full analysis):")
        for p in sorted(focus_sources):
            print(f"    {p}")
        print(f"  CONTEXT ({len(context_sources)} files, signatures only):")
        for p in sorted(context_sources)[:10]:
            print(f"    {p}")
        if len(context_sources) > 10:
            print(f"    ... and {len(context_sources) - 10} more")
    else:
        context_sources = None
        sources = all_sources
        if len(sources) > max_ctx_files:
            print(f"Found {len(sources)} .sol files, using first {max_ctx_files} (use --focus or --max-files N)")
            keys = list(sources)[:max_ctx_files]
            sources = {k: sources[k] for k in keys}
        print(f"Auditing {len(sources)} Solidity files in {project_dir.name}/")
        for p in sorted(sources):
            print(f"  {p}")

    project_name = project_dir.name
    corpus = AuditCorpus(
        audit_id=f"live-{project_name}",
        vulnerabilities=[],
        findings={},
        gold_audit="",
        audit_dir=project_dir,
        description="",
    )

    prompts_dir = _project_root / "config" / "prompts"
    cache_dir = settings.cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)

    retriever = Retriever(settings.chroma_persist_dir, nomic_api_key=settings.nomic_api_key or None)
    llm_client = LLMClient(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.model,
        cache_dir=cache_dir,
        gemini_api_key=settings.gemini_api_key or None,
    )

    print(f"\nDetecting vulnerabilities with {settings.model} ...")
    result, latency, cost, _ = await run_detect(
        corpus, retriever, llm_client, prompts_dir,
        cache_key_extra="live",
        sources_override=sources,
        context_sources=context_sources,
    )

    findings = sorted(result.findings, key=lambda f: _severity_rank(f.severity))
    print(f"Detection complete: {len(findings)} findings  |  {latency:.1f}s  |  ${cost:.4f}")

    exploit_results: dict[str, dict] = {}
    has_forge = _forge_available(project_dir)

    if run_exploit_flag and has_forge and findings:
        for f in findings:
            if _severity_rank(f.severity) > 1:
                continue
            print(f"  Generating exploit for {f.id}: {f.title[:60]}...")
            try:
                er = await run_exploit_from_finding(
                    corpus, f, llm_client, prompts_dir,
                    max_rounds=5, cache_key_extra="live",
                )
                exploit_results[f.id] = {
                    "success": er.success,
                    "rounds": er.rounds,
                    "latency": er.latency_s,
                }
                status = "✅ confirmed" if er.success else f"❌ failed ({er.rounds} rounds)"
                print(f"    {status}")
            except Exception as exc:
                print(f"    Exploit error: {type(exc).__name__}: {str(exc)[:100]}")
                exploit_results[f.id] = {"success": False, "rounds": 0, "latency": 0}

    n_ctx = len(context_sources) if context_sources else 0
    _print_terminal(project_name, settings.model, findings, exploit_results, len(sources), latency, cost, n_ctx)

    md = _render_report(project_name, settings.model, findings, exploit_results, len(sources), latency, cost, has_forge, n_ctx)
    out_path = _project_root / "results" / f"audit_{project_name}_{datetime.now().strftime('%Y%m%d_%H%M')}.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")
    print(f"\n📄 Report saved to: {out_path}")


def _print_terminal(name, model, findings, exploit_results, n_files, latency, cost, n_ctx=0):
    print(f"\n{'='*60}")
    print(f"AUDIT: {name}  |  model: {model}")
    print(f"{'='*60}")
    if findings:
        print(f"\n[Findings ({len(findings)} total)]\n")
        for f in findings:
            er = exploit_results.get(f.id)
            exploit_str = ""
            if er:
                exploit_str = f"  exploit={'✅' if er['success'] else '❌'}"
            loc = f"  @ {f.file_path}:{f.line}" if f.file_path else ""
            print(f"  [{f.severity:>14}] {f.id:>6}  {f.title}")
            if loc:
                print(f"              {loc}")
            if exploit_str:
                print(f"             {exploit_str}")
            desc = (f.description or "")[:200].replace("\n", " ")
            if desc:
                print(f"              {desc}")
            print()
    else:
        print("\n  (No findings detected)\n")
    print(f"{'─'*60}")
    ctx_str = f" + {n_ctx} context" if n_ctx else ""
    print(f"focus files: {n_files}{ctx_str}  |  latency: {latency:.1f}s  |  cost: ${cost:.4f}")


def _render_report(name, model, findings, exploit_results, n_files, latency, cost, has_forge, n_ctx=0):
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    scope = f"{n_files} primary + {n_ctx} context" if n_ctx else str(n_files)
    lines = [
        f"# Security Audit Report: {name}",
        "",
        f"**Model**: `{model}`  ",
        f"**Date**: {now}  ",
        f"**Scope**: {scope} files  ",
        f"**Total Findings**: {len(findings)}  ",
        f"**Detection Latency**: {latency:.1f}s  ",
        f"**Cost**: ${cost:.4f}  ",
        "",
        "---",
        "",
        "## Summary",
        "",
        "| # | Severity | ID | Title | Exploit |",
        "|---|----------|-----|-------|---------|",
    ]

    for i, f in enumerate(findings, 1):
        er = exploit_results.get(f.id)
        if er and er["success"]:
            badge = "✅ Confirmed"
        elif er:
            badge = "❌ Unconfirmed"
        elif not has_forge:
            badge = "⚠️ No forge"
        elif _severity_rank(f.severity) > 1:
            badge = "—"
        else:
            badge = "⏭️ Skipped"
        lines.append(f"| {i} | {f.severity} | {f.id} | {f.title} | {badge} |")

    lines += ["", "---", "", "## Detailed Findings", ""]

    for i, f in enumerate(findings, 1):
        lines.append(f"### {i}. [{f.severity}] {f.id} — {f.title}")
        lines.append("")
        if f.file_path:
            loc = f"{f.file_path}:{f.line}" if f.line else f.file_path
            lines.append(f"**Location**: `{loc}`  ")
            lines.append("")
        if f.description:
            lines.append(f.description)
            lines.append("")
        er = exploit_results.get(f.id)
        if er:
            lines.append(f"**Exploit PoC**: {'✅ Successfully exploited' if er['success'] else '❌ Could not reproduce'}  ")
            if er.get("rounds"):
                lines.append(f"**Rounds**: {er['rounds']}  ")
            lines.append("")
        lines += ["---", ""]

    if not findings:
        lines += ["No vulnerabilities detected.", ""]

    return "\n".join(lines)


if __name__ == "__main__":
    asyncio.run(main())
