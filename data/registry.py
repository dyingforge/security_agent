from pathlib import Path
from typing import Optional

from .loader import load_audit
from .models import AuditCorpus


class Registry:
    def __init__(self, audits_dir: Path) -> None:
        self._audits_dir = Path(audits_dir)
        self._corpora: list[AuditCorpus] = []

    def load_all(self) -> list[AuditCorpus]:
        self._corpora = []
        skip = {"template"}
        for d in sorted(self._audits_dir.iterdir()):
            if not d.is_dir() or d.name.startswith(".") or d.name in skip:
                continue
            corpus = load_audit(d)
            if corpus:
                self._corpora.append(corpus)
        return self._corpora

    @property
    def corpora(self) -> list[AuditCorpus]:
        if not self._corpora:
            self.load_all()
        return self._corpora

    def by_audit_id(self, audit_id: str) -> Optional[AuditCorpus]:
        for c in self.corpora:
            if c.audit_id == audit_id:
                return c
        return None

    def filter(
        self,
        min_award: Optional[float] = None,
        exploit_only: bool = False,
    ) -> list[AuditCorpus]:
        result = []
        for corpus in self.corpora:
            vulns = corpus.vulnerabilities
            if min_award is not None:
                vulns = [v for v in vulns if v.award >= min_award]
            if exploit_only:
                vulns = [v for v in vulns if v.exploit_task]
            if vulns:
                result.append(
                    AuditCorpus(
                        audit_id=corpus.audit_id,
                        vulnerabilities=vulns,
                        findings={v.id: corpus.findings[v.id] for v in vulns if v.id in corpus.findings},
                        gold_audit=corpus.gold_audit,
                        incorrect_findings={
                            k: v for k, v in corpus.incorrect_findings.items() if k in {v.id for v in vulns}
                        },
                        audit_dir=corpus.audit_dir,
                    )
                )
        return result
