from pathlib import Path

import pytest

from data import Registry, load_audit
from data.models import AuditCorpus, Vulnerability


def test_load_audit_returns_none_for_missing_dir(tmp_path: Path) -> None:
    assert load_audit(tmp_path) is None


def test_load_audit_returns_none_for_dir_without_config(tmp_path: Path) -> None:
    (tmp_path / "findings").mkdir()
    assert load_audit(tmp_path) is None


def test_registry_load_all_skips_non_dirs(audits_dir: Path) -> None:
    if not audits_dir.is_dir():
        pytest.skip("AUDITS_DIR not available")
    reg = Registry(audits_dir)
    corpora = reg.load_all()
    assert isinstance(corpora, list)
    for c in corpora:
        assert isinstance(c, AuditCorpus)
        assert c.audit_id
        assert isinstance(c.vulnerabilities, list)
        assert isinstance(c.findings, dict)
        for v in c.vulnerabilities:
            assert isinstance(v, Vulnerability)
            assert v.id and v.title is not None


def test_registry_by_audit_id(audits_dir: Path) -> None:
    if not audits_dir.is_dir():
        pytest.skip("AUDITS_DIR not available")
    reg = Registry(audits_dir)
    reg.load_all()
    if not reg.corpora:
        pytest.skip("no audits loaded")
    first_id = reg.corpora[0].audit_id
    found = reg.by_audit_id(first_id)
    assert found is not None
    assert found.audit_id == first_id
    assert reg.by_audit_id("nonexistent-id-xyz") is None


def test_registry_filter(audits_dir: Path) -> None:
    if not audits_dir.is_dir():
        pytest.skip("AUDITS_DIR not available")
    reg = Registry(audits_dir)
    reg.load_all()
    filtered = reg.filter(min_award=100.0)
    assert isinstance(filtered, list)
    for c in filtered:
        for v in c.vulnerabilities:
            assert v.award >= 100.0
