import asyncio
import json
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _audits_dir() -> Path:
    raw = os.environ.get("AUDITS_DIR", "")
    if raw and Path(raw).is_dir():
        return Path(raw).resolve()
    return Path(__file__).resolve().parent.parent / "frontier-evals" / "evmbench" / "audits"


def _settings():
    from config.settings import Settings
    return Settings()


async def _run_one(corpus, retriever, llm_client, embedding_fn, prompts_dir, cache_extra, rubric_model, sem):
    async with sem:
        from eval.scorer import run_eval
        return await run_eval(
            corpus,
            retriever,
            llm_client,
            embedding_fn,
            prompts_dir,
            cache_key_extra=cache_extra,
            rubric_model=rubric_model,
        )


async def main():
    settings = _settings()
    audits_dir = _audits_dir()
    if not audits_dir.is_dir():
        raise SystemExit("AUDITS_DIR not found")
    from data import Registry
    from knowledge import Retriever
    from knowledge.embedding import get_embedding_fn
    from agent.llm import LLMClient
    reg = Registry(audits_dir)
    reg.load_all()
    if not reg.corpora:
        raise SystemExit("No audits loaded")
    prompts_dir = Path(__file__).resolve().parent.parent / "config" / "prompts"
    chroma_dir = settings.chroma_persist_dir
    cache_dir = settings.cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)
    retriever = Retriever(
        chroma_dir,
        nomic_api_key=settings.nomic_api_key or None,
    )
    embedding_fn = get_embedding_fn(api_key=settings.nomic_api_key or None)
    llm_client = LLMClient(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.model,
        cache_dir=cache_dir,
        gemini_api_key=settings.gemini_api_key or None,
    )
    rubric_model = os.environ.get("RUBRIC_MODEL", "gpt-4o-mini")
    sem = asyncio.Semaphore(5)
    tasks = [
        _run_one(
            c, retriever, llm_client, embedding_fn, prompts_dir,
            cache_extra="run_eval", rubric_model=rubric_model, sem=sem,
        )
        for c in reg.corpora
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    evals = []
    for r in results:
        if isinstance(r, Exception):
            evals.append({"error": str(r)})
            continue
        evals.append(r.model_dump())
    out_path = Path(__file__).resolve().parent.parent / "results" / "evmbench_scores.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(evals, indent=2))
    from eval.scorer import format_eval_result, EvalResult
    for r in results:
        if isinstance(r, EvalResult):
            print(format_eval_result(r, settings.model))
            print()


if __name__ == "__main__":
    asyncio.run(main())
