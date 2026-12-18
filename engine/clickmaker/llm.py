"""Thin JSON-returning clients for Claude, OpenAI and Ollama (no SDKs, just HTTP)."""
from __future__ import annotations

import json
import re
import time

import httpx

from . import config


class LLMError(RuntimeError):
    pass


def provider_ready(settings: dict) -> tuple[bool, str]:
    p = settings.get("ai_provider", "offline")
    if p == "offline":
        return False, "offline"
    if p == "anthropic" and not config.get_secret("anthropic_api_key"):
        return False, "No Claude API key"
    if p == "openai" and not config.get_secret("openai_api_key"):
        return False, "No OpenAI API key"
    return True, p


def _extract_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    raise LLMError("The AI reply wasn't valid JSON.")


def complete_json(settings: dict, system: str, user: str, max_tokens: int = 4000) -> dict:
    p = settings.get("ai_provider")
    last: Exception | None = None
    for attempt in range(3):
        try:
            if p == "anthropic":
                txt = _anthropic(settings, system, user, max_tokens)
            elif p == "openai":
                txt = _openai(settings, system, user, max_tokens)
            elif p == "ollama":
                txt = _ollama(settings, system, user)
            else:
                raise LLMError("No AI provider configured")
            return _extract_json(txt)
        except (httpx.TransportError, LLMError) as e:
            last = e
            if isinstance(e, LLMError) and "status 4" in str(e) and "429" not in str(e):
                break
            time.sleep(2 * (attempt + 1))
        except (ValueError, KeyError, IndexError, TypeError) as e:
            # Reply wasn't JSON or not in the shape we expect: retry, then raise LLMError so
            # the pipeline falls back to the offline picker instead of failing the project.
            last = LLMError(f"Unexpected AI reply ({type(e).__name__}: {e})")
            time.sleep(2 * (attempt + 1))
    raise LLMError(str(last))


def _anthropic(s, system, user, max_tokens):
    r = httpx.post("https://api.anthropic.com/v1/messages", timeout=180, headers={
        "x-api-key": config.get_secret("anthropic_api_key") or "", "anthropic-version": "2023-06-01",
        "content-type": "application/json"}, json={
        "model": s.get("anthropic_model"), "max_tokens": max_tokens, "system": system,
        "messages": [{"role": "user", "content": user}]})
    if r.status_code != 200:
        raise LLMError(f"Claude API status {r.status_code}: {r.text[:300]}")
    return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")


def _openai(s, system, user, max_tokens):
    r = httpx.post("https://api.openai.com/v1/chat/completions", timeout=180, headers={
        "Authorization": f"Bearer {config.get_secret('openai_api_key')}"}, json={
        "model": s.get("openai_model"), "max_completion_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    if r.status_code != 200:
        raise LLMError(f"OpenAI API status {r.status_code}: {r.text[:300]}")
    return r.json()["choices"][0]["message"]["content"]


def _ollama(s, system, user):
    url = s.get("ollama_url", "http://127.0.0.1:11434").rstrip("/")
    try:
        r = httpx.post(f"{url}/api/chat", timeout=600, json={
            "model": s.get("ollama_model"), "stream": False, "format": "json",
            "options": {"num_ctx": 16384, "temperature": 0.3},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    except httpx.ConnectError as e:
        raise LLMError(f"Can't reach Ollama at {url}. Is it running?") from e
    if r.status_code != 200:
        raise LLMError(f"Ollama status {r.status_code}: {r.text[:300]}")
    return r.json()["message"]["content"]


def test(settings: dict) -> str:
    ok, why = provider_ready(settings)
    if not ok:
        return why if why == "offline" else f"Not ready: {why}"
    js = complete_json(settings, "Reply with JSON only.", 'Return {"ok": true, "model": "<your model name>"}', 100)
    return "Connected" + (f" ({js.get('model')})" if isinstance(js, dict) and js.get("model") else "")
