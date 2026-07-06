import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any, TypeVar

from diskcache import Cache
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


def _model_cost_per_million(model: str) -> tuple[float, float]:
    m = model.lower()
    if "gpt-4o-mini" in m:
        return 0.15, 0.60
    if "gpt-4o" in m:
        return 2.50, 10.0
    if "flash-lite" in m or "flash-8b" in m:
        return 0.075, 0.30
    if "gemini-2.0-flash" in m or "gemini-flash" in m:
        return 0.10, 0.40
    if "gemini-1.5-flash" in m:
        return 0.075, 0.30
    if "gemini-1.5-pro" in m or "gemini-2.5-pro" in m or "gemini-3" in m or "gemini-pro" in m:
        return 1.25, 5.00
    return 1.0, 4.0


def _usage_to_usd(model: str, usage: dict[str, int]) -> float:
    inp_pm, out_pm = _model_cost_per_million(model)
    in_tok = (
        usage.get("prompt_tokens")
        or usage.get("input_tokens")
        or usage.get("prompt_token_count")
        or 0
    )
    out_tok = (
        usage.get("completion_tokens")
        or usage.get("output_tokens")
        or usage.get("candidates_token_count")
        or 0
    )
    return (in_tok * inp_pm + out_tok * out_pm) / 1_000_000.0


def _prompt_hash(messages: list[dict[str, Any]]) -> str:
    blob = json.dumps(messages, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _is_gemini(model: str) -> bool:
    return model.lower().startswith("gemini")


_RETRY_DELAYS = [5.0, 15.0, 30.0, 60.0]

_TRANSIENT_MSGS = (
    "503", "429", "unavailable", "server disconnected",
    "connection reset", "connection error", "timed out",
    "eof occurred", "broken pipe", "remotedisconnected",
    "connectionresetbyremote",
)


def _is_transient(exc: BaseException) -> bool:
    msg = str(exc).lower()
    if any(t in msg for t in _TRANSIENT_MSGS):
        return True
    code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(code, int) and code in (503, 429, 500, 502, 504):
        return True
    exc_type = type(exc).__name__.lower()
    return any(t in exc_type for t in ("disconnect", "connectionerror", "timeout", "remotedisconnect"))


async def _retry(coro_fn, max_retries: int = 4):
    for attempt in range(max_retries + 1):
        try:
            return await coro_fn()
        except Exception as exc:
            if _is_transient(exc) and attempt < max_retries:
                delay = _RETRY_DELAYS[min(attempt, len(_RETRY_DELAYS) - 1)]
                print(f"  [llm] transient error ({type(exc).__name__}: {exc}), retry {attempt + 1}/{max_retries} in {delay:.0f}s …")
                await asyncio.sleep(delay)
                continue
            raise


def _extract_json(text: str) -> str:
    text = text.strip()
    if "```" in text:
        for part in text.split("```"):
            part = part.strip()
            if part.startswith("json"):
                part = part[4:].strip()
            if part.startswith("{"):
                return part
    return text


def _scan_json_state(text: str) -> tuple[bool, bool, list[str]]:
    in_string = False
    escape = False
    stack: list[str] = []
    for ch in text:
        if escape:
            escape = False
            continue
        if in_string:
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in ("{", "["):
            stack.append(ch)
        elif ch == "}" and stack and stack[-1] == "{":
            stack.pop()
        elif ch == "]" and stack and stack[-1] == "[":
            stack.pop()
    return in_string, escape, stack


def _close_json(text: str, in_string: bool, escape: bool, stack: list[str]) -> str:
    if in_string:
        if escape:
            text += "n"
        text += '"'
    for bracket in reversed(stack):
        text += "]" if bracket == "[" else "}"
    return text


def _repair_truncated_json(text: str) -> str:
    text = text.rstrip()
    if not text.startswith("{"):
        return text
    try:
        json.loads(text)
        return text
    except json.JSONDecodeError:
        pass

    in_string, escape, stack = _scan_json_state(text)
    attempt = _close_json(text, in_string, escape, stack)
    try:
        json.loads(attempt)
        return attempt
    except json.JSONDecodeError:
        pass

    for cut_ch in (",", ":", "{", "["):
        pos = text.rfind(cut_ch)
        if pos <= 0:
            continue
        candidate = text[:pos].rstrip()
        s_in, s_esc, s_stack = _scan_json_state(candidate)
        candidate = _close_json(candidate, s_in, s_esc, s_stack)
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            continue

    return attempt


def _messages_to_gemini(messages: list[dict[str, Any]]) -> tuple[str, list[dict]]:
    system_parts: list[str] = []
    contents: list[dict] = []
    for m in messages:
        role = m.get("role", "")
        content = str(m.get("content") or "")
        if role == "system":
            system_parts.append(content)
        elif role == "user":
            contents.append({"role": "user", "parts": [{"text": content}]})
        elif role == "assistant":
            contents.append({"role": "model", "parts": [{"text": content}]})
    if not contents:
        contents = [{"role": "user", "parts": [{"text": "proceed"}]}]
    return "\n\n".join(system_parts), contents


class LLMClient:
    def __init__(
        self,
        api_key: str,
        base_url: str | None = None,
        model: str = "gpt-4o",
        cache_dir: Path | str | None = None,
        gemini_api_key: str | None = None,
    ) -> None:
        self._model = model
        self._cache = Cache(str(cache_dir)) if cache_dir else None
        self._gemini_client = None
        self._openai_client = None
        effective_gemini_key = gemini_api_key or (api_key if _is_gemini(model) and not base_url else None)
        if effective_gemini_key and _is_gemini(model):
            from google import genai
            self._gemini_client = genai.Client(api_key=effective_gemini_key)
            self._gemini_key = effective_gemini_key
        else:
            from openai import AsyncOpenAI
            self._openai_client = AsyncOpenAI(api_key=api_key, base_url=base_url)

    async def complete_structured(
        self,
        messages: list[dict[str, Any]],
        response_model: type[T],
        cache_key_extra: str = "",
        model_override: str | None = None,
        max_output_tokens: int = 16384,
    ) -> tuple[T, float, float, dict[str, int]]:
        model = model_override or self._model
        prompt_hash = _prompt_hash(messages)
        cache_key = f"{model}:{prompt_hash}:{cache_key_extra}" if self._cache else None
        if self._cache and cache_key:
            raw = self._cache.get(cache_key)
            if raw is not None:
                parsed = response_model.model_validate_json(raw["body"])
                return parsed, 0.0, 0.0, raw.get("usage") or {}

        if self._gemini_client is not None and _is_gemini(model):
            return await self._complete_gemini(messages, response_model, model, cache_key, max_output_tokens)
        if self._openai_client is None:
            from google import genai
            client = genai.Client(api_key=self._gemini_key)
            return await self._complete_gemini_with_client(client, messages, response_model, model, cache_key, max_output_tokens)
        return await self._complete_openai(messages, response_model, model, cache_key)

    async def _complete_gemini(
        self,
        messages: list[dict[str, Any]],
        response_model: type[T],
        model: str,
        cache_key: str | None,
        max_output_tokens: int = 16384,
    ) -> tuple[T, float, float, dict[str, int]]:
        return await self._complete_gemini_with_client(
            self._gemini_client, messages, response_model, model, cache_key, max_output_tokens
        )

    async def _complete_gemini_with_client(
        self,
        client,
        messages: list[dict[str, Any]],
        response_model: type[T],
        model: str,
        cache_key: str | None,
        max_output_tokens: int = 16384,
    ) -> tuple[T, float, float, dict[str, int]]:
        from google.genai import types

        system_instruction, contents = _messages_to_gemini(messages)
        config_kwargs: dict[str, Any] = {
            "response_mime_type": "application/json",
            "max_output_tokens": max_output_tokens,
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction

        start = time.perf_counter()
        resp = await _retry(lambda: client.aio.models.generate_content(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(**config_kwargs),
        ))
        latency = time.perf_counter() - start

        content = ""
        if resp.candidates and resp.candidates[0].content.parts:
            content = resp.candidates[0].content.parts[0].text or ""
        content = _extract_json(content)
        content = _repair_truncated_json(content)
        parsed = response_model.model_validate_json(content)

        usage: dict[str, int] = {}
        if resp.usage_metadata:
            usage = {
                "prompt_tokens": resp.usage_metadata.prompt_token_count or 0,
                "completion_tokens": resp.usage_metadata.candidates_token_count or 0,
                "total_tokens": resp.usage_metadata.total_token_count or 0,
            }
        cost = _usage_to_usd(model, usage)

        if self._cache and cache_key and parsed is not None:
            self._cache.set(cache_key, {"body": parsed.model_dump_json(), "usage": usage})

        return parsed, latency, cost, usage

    async def _complete_openai(
        self,
        messages: list[dict[str, Any]],
        response_model: type[T],
        model: str,
        cache_key: str | None,
    ) -> tuple[T, float, float, dict[str, int]]:
        start = time.perf_counter()
        resp = await _retry(lambda: self._openai_client.chat.completions.create(
            model=model,
            messages=messages,
        ))
        latency = time.perf_counter() - start
        content = _extract_json((resp.choices[0].message.content or "").strip())
        parsed = response_model.model_validate_json(content)
        usage = dict(resp.usage) if resp.usage else {}
        cost = _usage_to_usd(model, usage)

        if self._cache and cache_key and parsed is not None:
            self._cache.set(cache_key, {"body": parsed.model_dump_json(), "usage": usage})

        return parsed, latency, cost, usage
