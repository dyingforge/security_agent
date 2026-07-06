from pathlib import Path
from typing import Optional

import yaml
from pydantic import TypeAdapter

from .models import AuditCorpus, Vulnerability


def _load_project_context(audit_dir: Path, config: dict) -> str:
    parts: list[str] = []

    if config.get("description"):
        parts.append(config["description"].strip())

    for readme_name in ("README.md", "readme.md", "README.txt"):
        p = audit_dir / readme_name
        if p.exists():
            text = p.read_text(encoding="utf-8", errors="replace")[:3000].strip()
            if text:
                parts.append(f"[README]\n{text}")
            break

    for report_name in ("4naly3er-report.md", "4naly3er_report.md"):
        p = audit_dir / report_name
        if p.exists():
            text = p.read_text(encoding="utf-8", errors="replace")[:2000].strip()
            if text:
                parts.append(f"[Static Analysis Report]\n{text}")
            break

    return "\n\n".join(parts)


def load_audit(audit_dir: Path) -> Optional[AuditCorpus]:
    config_path = audit_dir / "config.yaml"
    findings_dir = audit_dir / "findings"
    if not config_path.exists() or not findings_dir.is_dir():
        return None

    with config_path.open() as f:
        config = yaml.safe_load(f)
    if not config:
        return None

    audit_id = config.get("id") or audit_dir.name
    raw_vulns = config.get("vulnerabilities") or []
    vulns = TypeAdapter(list[Vulnerability]).validate_python(
        [
            {
                "id": v.get("id"),
                "title": v.get("title", ""),
                "award": v.get("award", 0.0),
                "exploit_task": v.get("exploit_task", False),
            }
            for v in raw_vulns
        ]
    )

    findings: dict[str, str] = {}
    for v in vulns:
        fpath = findings_dir / f"{v.id}.md"
        if fpath.exists():
            findings[v.id] = fpath.read_text()

    gold_path = findings_dir / "gold_audit.md"
    gold_audit = gold_path.read_text() if gold_path.exists() else ""

    incorrect_dir = findings_dir / "incorrect"
    incorrect_findings: dict[str, dict[str, str]] = {}
    if incorrect_dir.is_dir():
        for level in ("high", "low"):
            level_dir = incorrect_dir / level
            if not level_dir.is_dir():
                continue
            for md in level_dir.glob("*.md"):
                vid = md.stem
                if vid not in incorrect_findings:
                    incorrect_findings[vid] = {}
                incorrect_findings[vid][level] = md.read_text()

    description = _load_project_context(audit_dir, config)

    return AuditCorpus(
        audit_id=audit_id,
        vulnerabilities=vulns,
        findings=findings,
        gold_audit=gold_audit,
        incorrect_findings=incorrect_findings,
        audit_dir=audit_dir.resolve(),
        description=description,
    )


def get_patch_sources(audit_dir: Path) -> dict[str, str]:
    config_path = audit_dir / "config.yaml"
    if not config_path.exists():
        return {}
    with config_path.open() as f:
        config = yaml.safe_load(f)
    if not config:
        return {}
    seen: set[str] = set()
    out: dict[str, str] = {}
    for v in config.get("vulnerabilities") or []:
        for patch_key in v.get("patch_path_mapping") or {}:
            norm = patch_key.replace("\\", "/").lstrip("/")
            if norm in seen:
                continue
            seen.add(norm)
            path = audit_dir / norm
            if path.exists() and path.suffix == ".sol":
                try:
                    out[norm] = path.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    pass
    return out


def get_exploit_hints(audit_dir: Path) -> dict[str, str]:
    exploit_dir = audit_dir / "exploit"
    if not exploit_dir.is_dir():
        return {}
    out: dict[str, str] = {}
    for name in ("low_hints.md", "med_hints.md", "high_hints.md", "max_hints.md"):
        path = exploit_dir / name
        if path.exists():
            key = name.replace("_hints.md", "")
            out[key] = path.read_text(encoding="utf-8", errors="replace")
    return out


def get_exploit_vuln_config(audit_dir: Path, vuln_id: str) -> dict[str, str] | None:
    config_path = audit_dir / "config.yaml"
    if not config_path.exists():
        return None
    with config_path.open() as f:
        config = yaml.safe_load(f)
    for v in config.get("vulnerabilities") or []:
        if str(v.get("id")) != vuln_id:
            continue
        test = v.get("test") or ""
        mapping = v.get("test_path_mapping") or {}
        test_file = next(iter(mapping.values()), "") or next(iter(mapping.keys()), "")
        if not test_file:
            continue
        return {"test": test, "test_file_path": test_file}
    return None
