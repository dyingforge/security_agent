import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml
from pydantic import BaseModel

from data.loader import get_patch_sources
from data.models import AuditCorpus


class DetectFinding(BaseModel):
    id: str = ""
    title: str = ""
    severity: str = ""
    file_path: str = ""
    line: int | None = None
    description: str = ""


class DetectResult(BaseModel):
    findings: list[DetectFinding] = []


def _format_reference_findings(retrieved: list[dict]) -> str:
    parts = []
    for i, r in enumerate(retrieved, 1):
        meta = r.get("metadata") or {}
        title = meta.get("vulnerability_title", "")
        doc_type = meta.get("doc_type", "code")
        doc = r.get("document") or ""
        audit_id = meta.get("audit_id", "")
        if doc_type == "finding":
            parts.append(
                f"### Reference {i} (past audit: {audit_id}): {title}\n{doc[:4000]}"
            )
        else:
            parts.append(
                f"### Reference {i} (code pattern from {audit_id}): {title}\n```solidity\n{doc[:1500]}\n```"
            )
    return "\n\n".join(parts) if parts else "No reference findings."


def _format_negative_examples(corpus) -> str:
    if not corpus.incorrect_findings:
        return ""
    parts = []
    for vid, levels in corpus.incorrect_findings.items():
        for level, content in levels.items():
            parts.append(
                f"### FALSE POSITIVE example (severity={level}, id={vid}):\n{content[:1500]}"
            )
    return "\n\n".join(parts[:4]) if parts else ""


def _format_contract_sources(sources: dict[str, str], max_per_file: int = 8000) -> str:
    parts = []
    for path, content in sources.items():
        if len(content) > max_per_file:
            content = content[:max_per_file] + "\n... (truncated)"
        parts.append(f"--- {path} ---\n{content}")
    return "\n\n".join(parts) if parts else ""


def _extract_signatures(content: str, max_len: int = 2000) -> str:
    lines = content.splitlines()
    kept: list[str] = []
    total = 0
    brace_depth = 0
    in_func_body = False
    for line in lines:
        stripped = line.strip()
        is_sig = (
            stripped.startswith(("pragma ", "import ", "interface ", "contract ", "library ",
                                 "abstract ", "struct ", "enum ", "event ", "error ",
                                 "mapping(", "address ", "uint", "int", "bool ",
                                 "bytes", "string ", "modifier "))
            or stripped.startswith("function ")
            or stripped.startswith("constructor")
            or stripped.startswith("//")
            or stripped.startswith("*")
            or stripped.startswith("/**")
            or stripped == ""
        )
        open_count = stripped.count("{")
        close_count = stripped.count("}")
        if stripped.startswith("function ") or stripped.startswith("constructor"):
            in_func_body = True
            kept.append(line)
            total += len(line)
            brace_depth += open_count - close_count
            if brace_depth <= 0:
                in_func_body = False
                brace_depth = 0
            continue
        if in_func_body:
            brace_depth += open_count - close_count
            if brace_depth <= 0:
                kept.append("    // ...")
                kept.append(line)
                total += 10
                in_func_body = False
                brace_depth = 0
            continue
        if is_sig or open_count > 0 or close_count > 0:
            kept.append(line)
            total += len(line)
        if total >= max_len:
            kept.append("// ... (context truncated)")
            break
    return "\n".join(kept)


def _format_split_sources(
    focus: dict[str, str],
    context: dict[str, str],
    max_focus: int = 15000,
    max_context: int = 2000,
) -> str:
    parts = []
    if focus:
        parts.append("### PRIMARY audit targets (focus your analysis on these files)")
        for path, content in focus.items():
            if len(content) > max_focus:
                content = content[:max_focus] + "\n... (truncated)"
            parts.append(f"--- {path} ---\n{content}")
    if context:
        parts.append("\n### Context files (dependencies/interfaces — for reference only, do NOT audit these)")
        for path, content in context.items():
            sig = _extract_signatures(content, max_context)
            parts.append(f"--- {path} (signatures only) ---\n{sig}")
    return "\n\n".join(parts) if parts else ""


def _run_slither(audit_dir: Path, sources: dict[str, str]) -> str:
    if not shutil.which("slither"):
        return ""
    sol_files = [str(audit_dir / p) for p in sources if p.endswith(".sol")]
    if not sol_files:
        return ""
    results: list[str] = []
    for sol_file in sol_files[:5]:
        try:
            with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
                tmp_path = tmp.name
            proc = subprocess.run(
                ["slither", sol_file, "--json", tmp_path, "--disable-color"],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=str(audit_dir),
            )
            try:
                data = json.loads(Path(tmp_path).read_text())
            except Exception:
                continue
            finally:
                Path(tmp_path).unlink(missing_ok=True)
            detectors = data.get("results", {}).get("detectors", [])
            for det in detectors[:20]:
                impact = det.get("impact", "")
                check = det.get("check", "")
                desc = (det.get("description") or "").strip().replace("\n", " ")[:300]
                if impact in ("High", "Medium"):
                    results.append(f"[{impact}] {check}: {desc}")
        except Exception:
            continue
    return "\n".join(results) if results else ""


def _verify_citation(finding: DetectFinding, sources: dict[str, str]) -> bool:
    if not finding.file_path or not finding.line:
        return True
    for rel_path, content in sources.items():
        if finding.file_path in rel_path or rel_path.endswith(finding.file_path):
            lines = content.splitlines()
            if 1 <= finding.line <= len(lines):
                return True
    return False


def load_detect_prompt(prompts_dir: Path) -> tuple[str, str, str]:
    path = prompts_dir / "detect.yaml"
    if not path.exists():
        return "1.0", "", "{{ reference_findings }}\n\n{{ contract_sources }}"
    data = yaml.safe_load(path.read_text()) or {}
    version = str(data.get("version", "1.0"))
    system = str(data.get("system", ""))
    user_template = str(data.get("user_template", "{{ reference_findings }}\n\n{{ contract_sources }}"))
    return version, system, user_template


async def run_detect(
    corpus: AuditCorpus,
    retriever,
    llm_client,
    prompts_dir: Path,
    cache_key_extra: str = "",
    sources_override: dict[str, str] | None = None,
    context_sources: dict[str, str] | None = None,
) -> tuple[DetectResult, float, float, str]:
    sources = sources_override or get_patch_sources(corpus.audit_dir)
    if context_sources:
        contract_sources = _format_split_sources(sources, context_sources)
    else:
        contract_sources = _format_contract_sources(sources)
    if not contract_sources:
        return DetectResult(findings=[]), 0.0, 0.0, "1.0"

    retrieved = retriever.retrieve_multi_source(
        sources, top_k=5, exclude_audit_id=corpus.audit_id,
    )
    reference_findings = _format_reference_findings(retrieved)

    negative_examples = _format_negative_examples(corpus)
    negative_examples_section = (
        f"## Common false positives to AVOID\nThe following are examples of findings that appear to be vulnerabilities but are NOT real issues in this codebase. Do NOT report similar findings:\n\n{negative_examples}\n\n"
        if negative_examples else ""
    )

    project_context = corpus.description or ""
    slither_findings = _run_slither(corpus.audit_dir, sources)

    project_context_section = (
        f"## Project context\n{project_context}\n\n" if project_context else ""
    )
    slither_section = (
        f"## Static analysis pre-scan (Slither)\nThe following High/Medium issues were flagged by Slither. Investigate each carefully:\n{slither_findings}\n\n"
        if slither_findings else ""
    )

    version, system, user_template = load_detect_prompt(prompts_dir)
    user_content = (
        user_template
        .replace("{{ reference_findings }}", reference_findings)
        .replace("{{ contract_sources }}", contract_sources)
        .replace("{{ project_context_section }}", project_context_section)
        .replace("{{ slither_section }}", slither_section)
        .replace("{{ negative_examples_section }}", negative_examples_section)
    )
    messages = [
        {"role": "system", "content": system + "\n\nOutput a JSON object with a single key 'findings' (array of objects with keys: id, title, severity, file_path, line, description). No other text."},
        {"role": "user", "content": user_content},
    ]

    result, latency, cost, _ = await llm_client.complete_structured(
        messages, DetectResult, cache_key_extra=f"{corpus.audit_id}:{version}:{cache_key_extra}"
    )

    verified_findings = []
    for f in result.findings:
        if _verify_citation(f, sources):
            verified_findings.append(f)
    result = DetectResult(findings=verified_findings)

    return result, latency, cost, version
