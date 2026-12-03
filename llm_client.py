"""
Lightweight stdlib HTTPS LLM client reading model credentials from `.env`.
Supports chat completion endpoints configured via environment variables.
"""
import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

import db as _env_loader  # ensures .env is loaded


def _resolve_chat_endpoint() -> str:
    complete = (os.getenv("AZURE_OPENAI_COMPLETE_ENDPOINT") or "").strip()
    if complete:
        return complete
    base = (os.getenv("AZURE_OPENAI_ENDPOINT") or "").strip().rstrip("/")
    dep = (os.getenv("AZURE_OPENAI_DEPLOYMENT") or "gpt-4o").strip()
    ver = (os.getenv("AZURE_OPENAI_API_VERSION") or "2025-01-01-preview").strip()
    if not base:
        return ""
    return f"{base}/openai/deployments/{dep}/chat/completions?api-version={ver}"


def call_env_llm(
    prompt: str,
    system_prompt: str = "You are a senior software architect and technical writer.",
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    response_format: str = "text",
    timeout: int = 35,
) -> Dict[str, Any]:
    """
    Call the LLM configured in `.env`. Returns:
    { "ok": bool, "content": str, "model": str, "tokens_used": int, "error": str }
    """
    _env_loader.load_env_file()
    api_key = (os.getenv("AZURE_OPENAI_API_KEY") or "").strip()
    endpoint = _resolve_chat_endpoint()
    deployment = (os.getenv("AZURE_OPENAI_DEPLOYMENT") or "gpt-4o").strip()

    if not api_key or not endpoint:
        return {
            "ok": False,
            "content": "",
            "model": deployment,
            "tokens_used": 0,
            "error": "LLM endpoint or API key is not configured in .env.",
        }

    temp = float(os.getenv("AZURE_OPENAI_TEMPERATURE", "0.4")) if temperature is None else float(temperature)
    tokens = int(os.getenv("AZURE_OPENAI_MAX_TOKENS", "4096")) if max_tokens is None else int(max_tokens)

    payload: Dict[str, Any] = {
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "temperature": temp,
        "max_tokens": tokens,
    }
    if response_format == "json":
        payload["response_format"] = {"type": "json_object"}

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "api-key": api_key,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices") or []
        content = ""
        if choices:
            content = (choices[0].get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        return {
            "ok": True,
            "content": content,
            "model": data.get("model") or deployment,
            "tokens_used": int(usage.get("total_tokens") or 0),
            "error": "",
        }
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        return {
            "ok": False,
            "content": "",
            "model": deployment,
            "tokens_used": 0,
            "error": f"HTTP {e.code}: {err_body[:300]}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "content": "",
            "model": deployment,
            "tokens_used": 0,
            "error": str(exc),
        }
