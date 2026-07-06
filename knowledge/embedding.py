import os
from typing import Callable

import numpy as np


def _normalize(vectors: list[list[float]]) -> list[list[float]]:
    arr = np.array(vectors, dtype=np.float64)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1, norms)
    return (arr / norms).tolist()


def _nomic_api_embed(
    texts: list[str],
    task_type: str = "search_document",
    model: str = "nomic-embed-text-v1.5",
    batch_size: int = 100,
) -> list[list[float]]:
    from nomic import embed

    out: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        result = embed.text(
            texts=batch,
            model=model,
            task_type=task_type,
        )
        out.extend(result["embeddings"])
    return _normalize(out)


def get_embedding_fn(
    api_key: str | None = None,
    model: str = "nomic-embed-text-v1.5",
) -> Callable[[list[str], str | None], list[list[float]]]:
    key = api_key or os.environ.get("NOMIC_API_KEY", "").strip()
    if not key:
        raise ValueError("NOMIC_API_KEY is required for embeddings")
    from nomic import login

    login(token=key, tenant="production")

    def fn(input: list[str], prompt_name: str | None = None) -> list[list[float]]:
        task = "search_query" if prompt_name == "query" else "search_document"
        return _nomic_api_embed(input, task_type=task, model=model)

    return fn
