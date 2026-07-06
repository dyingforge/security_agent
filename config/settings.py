from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_base_url: str | None = Field(default=None, alias="OPENAI_BASE_URL")
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    audits_dir: Path = Field(default=Path("."), alias="AUDITS_DIR")
    model: str = Field(default="gpt-4o", alias="MODEL")
    chroma_persist_dir: Path = Field(default=Path(".chroma"), alias="CHROMA_PERSIST_DIR")
    nomic_api_key: str = Field(default="", alias="NOMIC_API_KEY")
    cache_dir: Path = Field(default=Path(".cache/llm"), alias="CACHE_DIR")
