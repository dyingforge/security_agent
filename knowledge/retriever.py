from pathlib import Path

import chromadb
from chromadb.config import Settings

from .chunker import CodeChunk, chunk_solidity_file
from .embedding import get_embedding_fn
from .indexer import VULN_TYPE_KEYWORDS


def _vuln_type_from_title(title: str) -> str:
    lower = title.lower()
    for keyword, vtype in VULN_TYPE_KEYWORDS:
        if keyword in lower:
            return vtype
    return "other"


class Retriever:
    AWARD_WEIGHT = 0.3

    def __init__(
        self,
        persist_dir: Path | str,
        collection_name: str = "securitas_solidity",
        *,
        nomic_api_key: str | None = None,
        embedding_model: str = "nomic-embed-text-v1.5",
    ) -> None:
        self._persist_dir = Path(persist_dir)
        self._collection_name = collection_name
        self._embedding_fn = get_embedding_fn(api_key=nomic_api_key, model=embedding_model)
        self._client = chromadb.PersistentClient(
            path=str(self._persist_dir),
            settings=Settings(anonymized_telemetry=False),
        )
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"description": "Solidity AST chunks with vulnerability metadata"},
        )

    def _embed_query(self, text: str) -> list[float]:
        return self._embedding_fn([text], prompt_name="query")[0]

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        vuln_type: str | None = None,
        vuln_type_from_title: str | None = None,
        exclude_audit_id: str | None = None,
    ) -> list[dict]:
        conditions: list[dict] = []
        if vuln_type:
            conditions.append({"vuln_type": vuln_type})
        elif vuln_type_from_title:
            conditions.append({"vuln_type": _vuln_type_from_title(vuln_type_from_title)})
        if exclude_audit_id:
            conditions.append({"audit_id": {"$ne": exclude_audit_id}})

        where = None
        if len(conditions) == 1:
            where = conditions[0]
        elif len(conditions) > 1:
            where = {"$and": conditions}

        n_fetch = min(top_k * 4, 50)
        query_embedding = self._embed_query(query)
        try:
            result = self._collection.query(
                query_embeddings=[query_embedding],
                n_results=n_fetch,
                where=where,
                include=["documents", "metadatas", "distances"],
            )
        except Exception:
            result = self._collection.query(
                query_embeddings=[query_embedding],
                n_results=n_fetch,
                include=["documents", "metadatas", "distances"],
            )

        if not result["ids"] or not result["ids"][0]:
            return []

        ids = result["ids"][0]
        docs = result["documents"][0]
        metadatas = result["metadatas"][0]
        distances = result["distances"][0]

        awards = [float(m.get("award", 0)) for m in metadatas]
        max_award = max(awards) if awards else 1.0
        if max_award <= 0:
            max_award = 1.0

        scored: list[tuple[float, dict]] = []
        for i, (doc_id, doc, meta, dist) in enumerate(zip(ids, docs, metadatas, distances)):
            similarity = 1.0 - (dist / 2.0) if dist is not None else 0.0
            award = float(meta.get("award", 0))
            final_score = similarity * (1.0 + self.AWARD_WEIGHT * award / max_award)
            scored.append((final_score, {"id": doc_id, "document": doc, "metadata": meta, "similarity": similarity}))

        scored.sort(key=lambda x: -x[0])
        return [s[1] for s in scored[:top_k]]

    def retrieve_for_contract(
        self,
        contract_source: str,
        file_path: str = "",
        top_k: int = 5,
        vuln_type: str | None = None,
        vuln_type_from_title: str | None = None,
        exclude_audit_id: str | None = None,
    ) -> list[dict]:
        chunks = chunk_solidity_file(contract_source, file_path)
        if not chunks:
            query = contract_source[:8000]
        else:
            query = "\n\n".join(c.text for c in chunks[:5])
        return self.retrieve(
            query,
            top_k=top_k,
            vuln_type=vuln_type,
            vuln_type_from_title=vuln_type_from_title,
            exclude_audit_id=exclude_audit_id,
        )

    def retrieve_multi_source(
        self,
        sources: dict[str, str],
        top_k: int = 5,
        exclude_audit_id: str | None = None,
    ) -> list[dict]:
        all_results: list[dict] = []
        seen_ids: set[str] = set()
        per_source_k = max(3, top_k)
        for file_path, content in sources.items():
            results = self.retrieve_for_contract(
                content, file_path, top_k=per_source_k,
                exclude_audit_id=exclude_audit_id,
            )
            for r in results:
                rid = r.get("id", "")
                if rid not in seen_ids:
                    seen_ids.add(rid)
                    all_results.append(r)
        all_results.sort(key=lambda x: -x.get("similarity", 0))
        return all_results[:top_k]
