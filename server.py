import asyncio
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

load_dotenv(Path(__file__).resolve().parent / ".env")

_project_root = Path(__file__).resolve().parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

app = FastAPI(title="Securitas Agent API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_audits: dict[str, dict[str, Any]] = {}
_upload_dir = _project_root / ".uploads"
_upload_dir.mkdir(exist_ok=True)


class AuditRequest(BaseModel):
    focus_files: list[str] = []


def _severity_rank(s: str) -> int:
    return {"high": 0, "critical": 0, "medium": 1, "low": 2, "informational": 3}.get(s.lower(), 4)


EXCLUDED_UPLOAD_DIRS = {"node_modules", ".git", "out", "cache-forge", "artifacts", ".deps"}


@app.post("/api/upload")
async def upload_files(files: list[UploadFile] = File(...)):
    session_id = uuid.uuid4().hex[:12]
    session_dir = _upload_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    uploaded = []
    for f in files:
        if not f.filename:
            continue
        rel = f.filename.replace("\\", "/")
        parts = rel.split("/")
        if any(p in EXCLUDED_UPLOAD_DIRS for p in parts):
            continue
        dest = session_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        content = await f.read()
        dest.write_bytes(content)
        uploaded.append(rel)
    sol_files = sorted(f for f in uploaded if f.endswith(".sol"))
    return {"session_id": session_id, "files": sorted(uploaded), "sol_files": sol_files}


@app.post("/api/audit/{session_id}")
async def start_audit(session_id: str, req: AuditRequest):
    session_dir = _upload_dir / session_id
    if not session_dir.is_dir():
        raise HTTPException(404, "Session not found")

    audit_id = f"{session_id}-{uuid.uuid4().hex[:6]}"
    _audits[audit_id] = {
        "status": "running",
        "phase": "detecting",
        "started_at": datetime.now().isoformat(),
        "findings": [],
        "focus_files": req.focus_files,
        "error": None,
    }
    asyncio.create_task(_run_audit(audit_id, session_dir, req.focus_files))
    return {"audit_id": audit_id, "status": "running"}


def _find_forge_root(d: Path) -> Path | None:
    for name in ("foundry.toml", "forge.toml"):
        if (d / name).exists():
            return d
        for p in d.rglob(name):
            return p.parent
    return None


async def _run_audit(audit_id: str, session_dir: Path, focus_files: list[str]):
    try:
        from config.settings import Settings
        from knowledge import Retriever
        from agent.llm import LLMClient
        from agent.tasks.detect import run_detect
        from agent.tasks.exploit import run_exploit_from_finding
        from data.models import AuditCorpus

        settings = Settings()

        all_sources: dict[str, str] = {}
        for sol in sorted(session_dir.rglob("*.sol")):
            rel = str(sol.relative_to(session_dir))
            try:
                all_sources[rel] = sol.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue

        if not all_sources:
            _audits[audit_id]["status"] = "error"
            _audits[audit_id]["error"] = "No .sol files found"
            return

        if focus_files:
            primary = {}
            context = {}
            for rel, content in all_sources.items():
                if any(p in rel or rel.endswith(p) for p in focus_files):
                    primary[rel] = content
                else:
                    context[rel] = content
            if not primary:
                primary = all_sources
                context = None
        else:
            primary = all_sources
            context = None

        corpus = AuditCorpus(
            audit_id=f"web-{audit_id}",
            vulnerabilities=[],
            findings={},
            gold_audit="",
            audit_dir=session_dir,
            description="",
        )

        cache_dir = settings.cache_dir
        cache_dir.mkdir(parents=True, exist_ok=True)
        retriever = Retriever(settings.chroma_persist_dir, nomic_api_key=settings.nomic_api_key or None)
        llm_client = LLMClient(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            model=settings.model,
            cache_dir=cache_dir,
            gemini_api_key=settings.gemini_api_key or None,
        )

        prompts_dir = _project_root / "config" / "prompts"

        _audits[audit_id]["phase"] = "detecting"
        result, latency, cost, _ = await run_detect(
            corpus, retriever, llm_client, prompts_dir,
            cache_key_extra=f"web-{audit_id}",
            sources_override=primary,
            context_sources=context,
        )

        findings_list = sorted(result.findings, key=lambda f: _severity_rank(f.severity))
        findings_data = []
        for f in findings_list:
            d = f.model_dump()
            d["exploit_status"] = "pending" if _severity_rank(f.severity) <= 1 else "skipped"
            findings_data.append(d)

        has_forge = _find_forge_root(session_dir) is not None
        _audits[audit_id].update({
            "findings": findings_data,
            "latency": round(latency, 1),
            "cost": round(cost, 4),
            "model": settings.model,
            "n_primary": len(primary),
            "n_context": len(context) if context else 0,
            "status": "detected",
            "phase": "detected",
            "has_forge": has_forge,
            "session_dir": str(session_dir),
        })
    except Exception as exc:
        _audits[audit_id]["status"] = "error"
        _audits[audit_id]["phase"] = "error"
        _audits[audit_id]["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"


class VerifyRequest(BaseModel):
    finding_indices: list[int] = []


@app.post("/api/verify/{audit_id}")
async def start_verify(audit_id: str, req: VerifyRequest):
    if audit_id not in _audits:
        raise HTTPException(404, "Audit not found")
    audit = _audits[audit_id]
    if audit["status"] not in ("detected", "done"):
        raise HTTPException(400, "Audit not ready for verification")
    session_dir = Path(audit.get("session_dir", ""))
    if not session_dir.is_dir():
        raise HTTPException(400, "Session directory missing")
    if not audit.get("has_forge"):
        raise HTTPException(400, "No Foundry project found — cannot verify")
    indices = req.finding_indices or [
        i for i, f in enumerate(audit["findings"])
        if _severity_rank(f["severity"]) <= 1
    ]
    for i in indices:
        if 0 <= i < len(audit["findings"]):
            audit["findings"][i]["exploit_status"] = "pending"
    audit["status"] = "running"
    audit["phase"] = "exploiting"
    asyncio.create_task(_run_verify(audit_id, session_dir, indices))
    return {"audit_id": audit_id, "status": "running", "verifying": len(indices)}


async def _run_verify(audit_id: str, session_dir: Path, indices: list[int]):
    try:
        from config.settings import Settings
        from agent.llm import LLMClient
        from agent.tasks.detect import DetectFinding
        from agent.tasks.exploit import run_exploit_from_finding
        from data.models import AuditCorpus

        settings = Settings()
        cache_dir = settings.cache_dir
        cache_dir.mkdir(parents=True, exist_ok=True)
        llm_client = LLMClient(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            model=settings.model,
            cache_dir=cache_dir,
            gemini_api_key=settings.gemini_api_key or None,
        )
        prompts_dir = _project_root / "config" / "prompts"
        forge_root = _find_forge_root(session_dir)
        if not forge_root:
            for i in indices:
                _audits[audit_id]["findings"][i]["exploit_status"] = "no_forge"
            _audits[audit_id].update({"status": "done", "phase": "done"})
            return

        forge_corpus = AuditCorpus(
            audit_id=f"web-{audit_id}",
            vulnerabilities=[], findings={}, gold_audit="",
            audit_dir=forge_root, description="",
        )
        forge_sources: dict[str, str] = {}
        for sol in sorted(forge_root.rglob("*.sol")):
            rel = str(sol.relative_to(forge_root))
            try:
                forge_sources[rel] = sol.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue

        for idx in indices:
            if idx < 0 or idx >= len(_audits[audit_id]["findings"]):
                continue
            fd = _audits[audit_id]["findings"][idx]
            _audits[audit_id]["findings"][idx]["exploit_status"] = "running"
            try:
                finding_obj = DetectFinding(**{
                    k: fd[k] for k in ("id", "title", "severity", "file_path", "line", "description")
                })
                er = await run_exploit_from_finding(
                    forge_corpus, finding_obj, llm_client, prompts_dir,
                    max_rounds=5, cache_key_extra=f"web-{audit_id}",
                    sources_override=forge_sources,
                )
                _audits[audit_id]["findings"][idx]["exploit_status"] = "verified" if er.success else "failed"
                _audits[audit_id]["findings"][idx]["exploit_rounds"] = er.rounds
            except Exception:
                _audits[audit_id]["findings"][idx]["exploit_status"] = "error"

        _audits[audit_id].update({
            "status": "done",
            "phase": "done",
            "finished_at": datetime.now().isoformat(),
        })
    except Exception as exc:
        _audits[audit_id]["status"] = "error"
        _audits[audit_id]["phase"] = "error"
        _audits[audit_id]["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"


@app.get("/api/audit/{audit_id}")
async def get_audit(audit_id: str):
    if audit_id not in _audits:
        raise HTTPException(404, "Audit not found")
    data = {k: v for k, v in _audits[audit_id].items() if k != "session_dir"}
    return data


@app.get("/api/audits")
async def list_audits():
    return [
        {"audit_id": k, "status": v["status"], "started_at": v.get("started_at")}
        for k, v in sorted(_audits.items(), key=lambda x: x[1].get("started_at", ""), reverse=True)
    ]


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8642, reload=True)
