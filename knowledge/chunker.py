from pathlib import Path

import tree_sitter_solidity as tss
from pydantic import BaseModel
from tree_sitter import Language, Node, Parser, Tree


class CodeChunk(BaseModel):
    text: str
    file_path: str
    start_line: int
    end_line: int
    contract_name: str = ""
    function_name: str = ""
    state_vars_summary: str = ""
    inheritance_summary: str = ""


SOLIDITY_LANGUAGE = Language(tss.language())
PARSER = Parser(SOLIDITY_LANGUAGE)


def _node_text(source: bytes, node: Node) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _line_of_offset(source: bytes, offset: int) -> int:
    return source[:offset].count(b"\n") + 1


def _collect_by_type(root: Node, source: bytes, node_type: str) -> list[Node]:
    result = []

    def walk(n: Node) -> None:
        if n.type == node_type:
            result.append(n)
        for i in range(n.child_count):
            walk(n.child(i))

    walk(root)
    return result


def _find_parent_contract(tree: Tree, source: bytes, node: Node) -> tuple[str, str, list[Node]]:
    contract_name = ""
    inheritance_summary = ""
    state_vars: list[Node] = []
    contracts = _collect_by_type(tree.root_node, source, "contract_declaration")
    containing = None
    for c in contracts:
        if c.start_byte <= node.start_byte and node.end_byte <= c.end_byte:
            if containing is None or (c.end_byte - c.start_byte) < (containing.end_byte - containing.start_byte):
                containing = c
    if not containing:
        return contract_name, inheritance_summary, state_vars
    for i in range(containing.child_count):
        c = containing.child(i)
        if c.type == "identifier":
            contract_name = _node_text(source, c)
            break
    for i in range(containing.child_count):
        c = containing.child(i)
        if c.type == "inheritance_specifier":
            inheritance_summary = _node_text(source, c)
            break
    body = containing.child_by_field_name("body")
    if body:
        for j in range(body.child_count):
            child = body.child(j)
            if child.type == "state_variable_declaration":
                state_vars.append(child)
    return contract_name, inheritance_summary, state_vars


def _state_vars_summary(source: bytes, state_vars: list[Node], max_len: int = 500) -> str:
    parts = [_node_text(source, n) for n in state_vars]
    s = " ".join(parts).replace("\n", " ").strip()
    if len(s) > max_len:
        s = s[: max_len - 3] + "..."
    return s


def chunk_solidity_file(content: str, file_path: str | Path = "") -> list[CodeChunk]:
    source = content.encode("utf-8")
    tree = PARSER.parse(source)
    root = tree.root_node
    if not root:
        return []

    function_nodes = _collect_by_type(root, source, "function_definition")
    fallback = _collect_by_type(root, source, "fallback_receive_definition")
    function_nodes.extend(fallback)
    chunks: list[CodeChunk] = []

    for fn in function_nodes:
        text = _node_text(source, fn)
        start_line = _line_of_offset(source, fn.start_byte)
        end_line = _line_of_offset(source, fn.end_byte)
        contract_name, inheritance_summary, state_vars = _find_parent_contract(tree, source, fn)
        state_vars_summary = _state_vars_summary(source, state_vars)
        name_node = fn.child_by_field_name("name")
        function_name = _node_text(source, name_node) if name_node else ""

        chunks.append(
            CodeChunk(
                text=text,
                file_path=str(file_path),
                start_line=start_line,
                end_line=end_line,
                contract_name=contract_name,
                function_name=function_name,
                state_vars_summary=state_vars_summary,
                inheritance_summary=inheritance_summary.strip(),
            )
        )

    if not chunks:
        for contract in _collect_by_type(root, source, "contract_declaration"):
            body = contract.child_by_field_name("body")
            if not body:
                continue
            for i in range(body.child_count):
                child = body.child(i)
                if child.type == "state_variable_declaration":
                    text = _node_text(source, child)
                    start_line = _line_of_offset(source, child.start_byte)
                    end_line = _line_of_offset(source, child.end_byte)
                    name_node = contract.child_by_field_name("name")
                    contract_name = _node_text(source, name_node) if name_node else ""
                    chunks.append(
                        CodeChunk(
                            text=text,
                            file_path=str(file_path),
                            start_line=start_line,
                            end_line=end_line,
                            contract_name=contract_name,
                            function_name="",
                            state_vars_summary=text.replace("\n", " ").strip()[:500],
                            inheritance_summary="",
                        )
                    )
                    break
            break

    if not chunks:
        chunks.append(
            CodeChunk(
                text=content[:8000],
                file_path=str(file_path),
                start_line=1,
                end_line=content.count("\n") + 1,
                contract_name="",
                function_name="",
                state_vars_summary="",
                inheritance_summary="",
            )
        )
    return chunks
