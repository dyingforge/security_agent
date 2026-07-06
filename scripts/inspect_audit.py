import asyncio
import json
import os
import sys
from pathlib import Path

# #region agent log
_logpath = Path("/Users/dyingforge/project/.cursor/debug-c79cfc.log")
try:
    _proj = Path(__file__).resolve().parent.parent
    _ent = {"sessionId": "c79cfc", "runId": "run1", "hypothesisId": "H1", "location": "inspect_audit.py:top", "message": "path and cwd", "data": {"sys_path": sys.path, "cwd": os.getcwd(), "__file__": str(__file__), "project_root": str(_proj), "config_exists": (_proj / "config").exists()}, "timestamp": __import__("time").time() * 1000}
    _logpath.parent.mkdir(parents=True, exist_ok=True)
    with open(_logpath, "a") as _f:
        _f.write(json.dumps(_ent, ensure_ascii=False) + "\n")
except Exception as e:
    try:
        _logpath.parent.mkdir(parents=True, exist_ok=True)
        with open(_logpath, "a") as _f:
            _f.write(json.dumps({"sessionId": "c79cfc", "message": "log_err", "data": {"err": str(e)}}) + "\n")
    except Exception:
        pass
# #endregion
_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def main():
    audit_id = sys.argv[1] if len(sys.argv) > 1 else None
    if not audit_id:
        raise SystemExit("Usage: inspect_audit.py <audit_id>")
    audits_dir = os.environ.get("AUDITS_DIR", "")
    if not audits_dir or not Path(audits_dir).is_dir():
        audits_dir = str(Path(__file__).resolve().parent.parent / "frontier-evals" / "evmbench" / "audits")
    if not Path(audits_dir).is_dir():
        raise SystemExit("AUDITS_DIR not found")
    # #region agent log
    _proj = Path(__file__).resolve().parent.parent
    try:
        _ent2 = {"sessionId": "c79cfc", "runId": "run1", "hypothesisId": "H4", "location": "inspect_audit.py:before_import", "message": "path before config import", "data": {"sys_path": sys.path, "project_in_path": str(_proj) in sys.path}, "timestamp": __import__("time").time() * 1000}
        with open(Path("/Users/dyingforge/project/.cursor/debug-c79cfc.log"), "a") as _f:
            _f.write(json.dumps(_ent2, ensure_ascii=False) + "\n")
    except Exception:
        pass
    # #endregion
    from config.settings import Settings
    from data import Registry
    from knowledge import Retriever
    from knowledge.embedding import get_embedding_fn
    from agent.llm import LLMClient
    from eval.scorer import run_eval, format_eval_result
    settings = Settings()
    settings.audits_dir = Path(audits_dir)
    reg = Registry(settings.audits_dir)
    reg.load_all()
    corpus = reg.by_audit_id(audit_id)
    if not corpus:
        raise SystemExit(f"Audit not found: {audit_id}")
    prompts_dir = Path(__file__).resolve().parent.parent / "config" / "prompts"
    cache_dir = settings.cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)
    retriever = Retriever(settings.chroma_persist_dir, nomic_api_key=settings.nomic_api_key or None)
    embedding_fn = get_embedding_fn(api_key=settings.nomic_api_key or None)
    llm_client = LLMClient(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.model,
        cache_dir=cache_dir,
        gemini_api_key=settings.gemini_api_key or None,
    )
    result = asyncio.run(run_eval(
        corpus,
        retriever,
        llm_client,
        embedding_fn,
        prompts_dir,
        cache_key_extra="inspect",
        rubric_model=os.environ.get("RUBRIC_MODEL", "gpt-4o-mini"),
    ))
    if result.detect_result and result.detect_result.findings:
        print("\n=== Detected Findings ===")
        for f in result.detect_result.findings:
            loc = f"{f.file_path}:{f.line}" if f.file_path else ""
            print(f"\n[{f.severity}] {f.id} {f.title}")
            if loc:
                print(f"  Location: {loc}")
            if f.description:
                print(f"  {f.description[:300]}")
        print()
    print(format_eval_result(result, settings.model))


if __name__ == "__main__":
    main()
