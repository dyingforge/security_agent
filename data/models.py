from pathlib import Path

from pydantic import BaseModel


class Vulnerability(BaseModel):
    id: str
    title: str
    award: float = 0.0
    exploit_task: bool = False


class AuditCorpus(BaseModel):
    audit_id: str
    vulnerabilities: list[Vulnerability]
    findings: dict[str, str]
    gold_audit: str
    incorrect_findings: dict[str, dict[str, str]] = {}
    audit_dir: Path
    description: str = ""
