from pathlib import Path
from typing import Any

import yaml
import chromadb
from chromadb.config import Settings

from .chunker import CodeChunk, chunk_solidity_file
from .embedding import get_embedding_fn
from data import Registry
from data.models import Vulnerability


VULN_TYPE_KEYWORDS = [
    ("reentrancy", "reentrancy"),
    ("re-entrancy", "reentrancy"),
    ("access control", "access-control"),
    ("access-control", "access-control"),
    ("permission", "access-control"),
    ("authorization", "access-control"),
    ("arithmetic", "arithmetic"),
    ("overflow", "arithmetic"),
    ("underflow", "arithmetic"),
    ("precision", "arithmetic"),
    ("rounding", "arithmetic"),
    ("integer", "arithmetic"),
    ("signature replay", "signature-replay"),
    ("replay", "signature-replay"),
    ("flash loan", "flash-loan"),
    ("oracle", "oracle"),
    ("price manipulation", "oracle"),
    ("logic", "logic"),
    ("invariant", "logic"),
    ("bypass", "logic"),
]


def _vuln_type_from_title(title: str) -> str:
    lower = title.lower()
    for keyword, vtype in VULN_TYPE_KEYWORDS:
        if keyword in lower:
            return vtype
    return "other"


class KnowledgeIndexer:
    def __init__(
        self,
        persist_dir: Path | str,
        collection_name: str = "securitas_solidity",
        *,
        nomic_api_key: str | None = None,
        embedding_model: str = "nomic-embed-text-v1.5",
    ) -> None:
        self._persist_dir = Path(persist_dir)
        self._persist_dir.mkdir(parents=True, exist_ok=True)
        self._collection_name = collection_name
        self._embedding_fn = get_embedding_fn(api_key=nomic_api_key, model=embedding_model)
        self._client = chromadb.PersistentClient(
            path=str(self._persist_dir),
            settings=Settings(anonymized_telemetry=False),
        )
        self._collection = None

    def _ensure_collection(self) -> chromadb.Collection:
        if self._collection is not None:
            return self._collection
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"description": "Solidity AST chunks with vulnerability metadata"},
        )
        return self._collection

    def _load_config(self, audit_dir: Path) -> dict[str, Any] | None:
        config_path = audit_dir / "config.yaml"
        if not config_path.exists():
            return None
        with config_path.open() as f:
            return yaml.safe_load(f)

    def _patch_to_vulns(self, config: dict, audit_id: str) -> dict[str, list[tuple[Vulnerability, str]]]:
        result: dict[str, list[tuple[Vulnerability, str]]] = {}
        vulns = config.get("vulnerabilities") or []
        for v in vulns:
            mapping = v.get("patch_path_mapping") or {}
            vuln = Vulnerability(
                id=v.get("id", ""),
                title=v.get("title", ""),
                award=float(v.get("award", 0)),
                exploit_task=bool(v.get("exploit_task", False)),
            )
            vtype = _vuln_type_from_title(vuln.title)
            for patch_key in mapping:
                norm = patch_key.replace("\\", "/").lstrip("/")
                if norm not in result:
                    result[norm] = []
                result[norm].append((vuln, vtype))
        return result

    def build(self, registry: Registry) -> int:
        try:
            self._client.delete_collection(self._collection_name)
        except Exception:
            pass
        self._collection = None
        coll = self._ensure_collection()
        ids: list[str] = []
        documents: list[str] = []
        metadatas: list[dict[str, str | float]] = []
        seen: set[str] = set()
        for corpus in registry.corpora:
            config = self._load_config(corpus.audit_dir)
            if not config:
                continue
            patch_to_vulns = self._patch_to_vulns(config, corpus.audit_id)
            for patch_rel, vuln_list in patch_to_vulns.items():
                patch_path = corpus.audit_dir / patch_rel
                if not patch_path.exists() or not patch_path.suffix == ".sol":
                    continue
                try:
                    content = patch_path.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
                chunks = chunk_solidity_file(content, str(patch_path))
                for chunk in chunks:
                    for vuln, vtype in vuln_list:
                        doc_id = f"{corpus.audit_id}|{vuln.id}|{chunk.start_line}|{patch_rel}"
                        if doc_id in seen:
                            continue
                        seen.add(doc_id)
                        display_text = chunk.text
                        if chunk.state_vars_summary:
                            display_text = f"[State: {chunk.state_vars_summary}]\n{chunk.text}"
                        if chunk.inheritance_summary:
                            display_text = f"[Inherits: {chunk.inheritance_summary}]\n{display_text}"
                        ids.append(doc_id)
                        documents.append(display_text)
                        metadatas.append({
                            "audit_id": corpus.audit_id,
                            "vulnerability_id": vuln.id,
                            "vulnerability_title": vuln.title[:500],
                            "award": vuln.award,
                            "vuln_type": vtype,
                            "doc_type": "code",
                            "file_path": chunk.file_path,
                            "start_line": chunk.start_line,
                            "end_line": chunk.end_line,
                            "contract_name": chunk.contract_name,
                            "function_name": chunk.function_name,
                        })

            for v_config in config.get("vulnerabilities") or []:
                vid = v_config.get("id", "")
                finding_text = corpus.findings.get(vid, "")
                if not finding_text.strip():
                    continue
                doc_id = f"{corpus.audit_id}|{vid}|finding"
                if doc_id in seen:
                    continue
                seen.add(doc_id)
                title = v_config.get("title", "")
                vtype = _vuln_type_from_title(title)
                combined = f"## [{vid}] {title}\n\n{finding_text[:6000]}"
                ids.append(doc_id)
                documents.append(combined)
                metadatas.append({
                    "audit_id": corpus.audit_id,
                    "vulnerability_id": vid,
                    "vulnerability_title": title[:500],
                    "award": float(v_config.get("award", 0)),
                    "vuln_type": vtype,
                    "doc_type": "finding",
                    "file_path": "",
                    "start_line": 0,
                    "end_line": 0,
                    "contract_name": "",
                    "function_name": "",
                })

        if not documents:
            return 0

        embeddings = self._embedding_fn(documents)
        coll.add(
            ids=ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
        )
        return len(ids)
