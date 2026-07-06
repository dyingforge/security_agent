import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _default_audits_dir() -> Path:
    p = Path(__file__).resolve().parent.parent / "frontier-evals" / "evmbench" / "audits"
    return p


@pytest.fixture
def audits_dir() -> Path:
    raw = os.environ.get("AUDITS_DIR", "")
    if raw and Path(raw).is_dir():
        return Path(raw).resolve()
    default = _default_audits_dir()
    if default.is_dir():
        return default
    return default


@pytest.fixture
def temp_chroma_dir(tmp_path: Path) -> Path:
    return tmp_path / "chroma_test"


@pytest.fixture(scope="module")
def audits_dir_module() -> Path:
    raw = os.environ.get("AUDITS_DIR", "")
    if raw and Path(raw).is_dir():
        return Path(raw).resolve()
    default = _default_audits_dir()
    if default.is_dir():
        return default
    return default


@pytest.fixture(scope="module")
def built_index(audits_dir_module: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, int]:
    from data import Registry
    from knowledge import KnowledgeIndexer

    if not audits_dir_module.is_dir():
        pytest.skip("AUDITS_DIR not available")
    reg = Registry(audits_dir_module)
    reg.load_all()
    if not reg.corpora:
        pytest.skip("no audits loaded")
    persist_dir = tmp_path_factory.mktemp("chroma_shared") / "chroma_test"
    indexer = KnowledgeIndexer(persist_dir=persist_dir)
    n = indexer.build(reg)
    return persist_dir, n


MINIMAL_SOL = """
pragma solidity ^0.8.0;

contract Foo {
    uint public x;

    function bar() public returns (uint) {
        return x;
    }
}
"""


@pytest.fixture
def minimal_sol() -> str:
    return MINIMAL_SOL.strip()
