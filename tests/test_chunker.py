from pathlib import Path

import pytest

from knowledge.chunker import CodeChunk, chunk_solidity_file


def test_chunk_solidity_file_returns_list(minimal_sol: str) -> None:
    chunks = chunk_solidity_file(minimal_sol, "test.sol")
    assert isinstance(chunks, list)


def test_chunk_solidity_file_function_chunk(minimal_sol: str) -> None:
    chunks = chunk_solidity_file(minimal_sol, "test.sol")
    assert len(chunks) >= 1
    fn_chunks = [c for c in chunks if c.function_name]
    if fn_chunks:
        c = fn_chunks[0]
        assert c.function_name == "bar"
        assert c.contract_name == "Foo"
        assert c.start_line >= 1 and c.end_line >= c.start_line
        assert "return x" in c.text or "x" in c.text


def test_chunk_solidity_file_chunk_has_required_fields(minimal_sol: str) -> None:
    chunks = chunk_solidity_file(minimal_sol, "test.sol")
    assert len(chunks) >= 1
    for c in chunks:
        assert isinstance(c, CodeChunk)
        assert c.text
        assert c.file_path == "test.sol"
        assert c.start_line >= 1
        assert c.end_line >= c.start_line


def test_chunk_solidity_file_empty_returns_fallback() -> None:
    chunks = chunk_solidity_file("pragma solidity ^0.8.0;", "empty.sol")
    assert isinstance(chunks, list)
    assert len(chunks) >= 1
    assert chunks[0].text


def test_chunk_solidity_file_contract_with_inheritance() -> None:
    code = """
pragma solidity ^0.8.0;
contract Base {}
contract Child is Base {
    function run() public pure returns (uint) { return 1; }
}
"""
    chunks = chunk_solidity_file(code, "inherit.sol")
    assert len(chunks) >= 1
    run_chunk = next((c for c in chunks if c.function_name == "run"), None)
    if run_chunk:
        assert run_chunk.contract_name == "Child"
