from pathlib import Path

import pytest

from knowledge import Retriever


def test_indexer_build(built_index: tuple[Path, int]) -> None:
    _persist_dir, n = built_index
    assert isinstance(n, int)
    assert n >= 0


def test_retriever_after_build(built_index: tuple[Path, int]) -> None:
    persist_dir, n = built_index
    if n == 0:
        pytest.skip("no documents indexed (no patch_path_mapping?)")
    retriever = Retriever(persist_dir=persist_dir)
    hits = retriever.retrieve("reentrancy external call", top_k=2)
    assert isinstance(hits, list)
    for h in hits:
        assert "metadata" in h
        assert "document" in h or "id" in h


def test_retriever_with_vuln_type_filter(built_index: tuple[Path, int]) -> None:
    persist_dir, n = built_index
    if n == 0:
        pytest.skip("no documents indexed")
    retriever = Retriever(persist_dir=persist_dir)
    hits = retriever.retrieve("access control", top_k=3, vuln_type="access-control")
    assert isinstance(hits, list)
    for h in hits:
        assert h.get("metadata", {}).get("vuln_type") == "access-control"


def test_retriever_for_contract(minimal_sol: str, built_index: tuple[Path, int]) -> None:
    persist_dir, n = built_index
    if n == 0:
        pytest.skip("no documents indexed")
    retriever = Retriever(persist_dir=persist_dir)
    hits = retriever.retrieve_for_contract(minimal_sol, file_path="Foo.sol", top_k=2)
    assert isinstance(hits, list)
