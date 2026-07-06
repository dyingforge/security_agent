import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))


def main():
    audits_dir_raw = os.environ.get("AUDITS_DIR", "")
    if audits_dir_raw and Path(audits_dir_raw).is_dir():
        audits_dir = Path(audits_dir_raw).resolve()
    else:
        audits_dir = _project_root / "frontier-evals" / "evmbench" / "audits"
    if not audits_dir.is_dir():
        raise SystemExit("AUDITS_DIR not found")

    from config.settings import Settings
    from data import Registry
    from knowledge import KnowledgeIndexer

    settings = Settings()
    persist_dir = settings.chroma_persist_dir
    persist_dir.mkdir(parents=True, exist_ok=True)

    reg = Registry(audits_dir)
    reg.load_all()
    print(f"Loaded {len(reg.corpora)} audits from {audits_dir}")

    indexer = KnowledgeIndexer(persist_dir=persist_dir)
    n = indexer.build(reg)
    print(f"Indexed {n} chunks → {persist_dir}")


if __name__ == "__main__":
    main()
