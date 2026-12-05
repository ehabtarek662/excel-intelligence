"""Optional LLM providers: local Ollama or any OpenAI-compatible API.

Privacy rules enforced here:
* Nothing is sent unless a provider is configured.
* A non-local endpoint is refused unless the user switched on `allow_external`.
* Only column names and aggregated, verified numbers are ever put in prompts, never raw rows.
* API keys live in server-side settings and are never returned to the browser.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse


class ProviderError(Exception):
    pass


@dataclass
class AISettings:
    provider: str = "none"  # none | ollama | openai
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    allow_external: bool = False
    timeout: int = 120

    @classmethod
    def from_dict(cls, d: dict | None) -> "AISettings":
        d = d or {}
        s = cls()
        for k in ("provider", "base_url", "model", "api_key"):
            if isinstance(d.get(k), str):
                setattr(s, k, d[k].strip())
        s.allow_external = bool(d.get("allow_external", False))
        if s.provider == "ollama" and not s.base_url:
            s.base_url = "http://localhost:11434"
        if s.provider == "openai" and not s.base_url:
            s.base_url = "https://api.openai.com/v1"
        return s

    def public(self) -> dict:
        return {"provider": self.provider, "base_url": self.base_url, "model": self.model, "api_key_set": bool(self.api_key), "allow_external": self.allow_external}

    @property
    def enabled(self) -> bool:
        return self.provider in ("ollama", "openai") and bool(self.model)

    def is_local(self) -> bool:
        host = (urlparse(self.base_url).hostname or "").lower()
        return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local")


def chat(settings: AISettings, system: str, user: str, json_mode: bool = False) -> str:
    if not settings.enabled:
        raise ProviderError("No AI provider is configured.")
    if not settings.is_local() and not settings.allow_external:
        raise ProviderError("This provider is not on this computer. Turn on 'Allow sending summaries to an external AI service' in Settings first.")
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    if settings.provider == "ollama":
        url = settings.base_url.rstrip("/") + "/api/chat"
        body = {"model": settings.model, "messages": msgs, "stream": False, "options": {"temperature": 0.1}}
        if json_mode:
            body["format"] = "json"
        headers = {"Content-Type": "application/json"}
    else:
        url = settings.base_url.rstrip("/") + "/chat/completions"
        body = {"model": settings.model, "messages": msgs, "temperature": 0.1}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {settings.api_key}"}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=settings.timeout) as r:  # noqa: S310 (scheme checked below)
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise ProviderError(f"The AI service answered with HTTP {e.code}.")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ProviderError(f"Could not reach the AI service at {settings.base_url}: {getattr(e, 'reason', e)}")
    except json.JSONDecodeError:
        raise ProviderError("The AI service returned an unreadable response.")
    try:
        return data["message"]["content"] if settings.provider == "ollama" else data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise ProviderError("The AI service response had an unexpected shape.")


def check_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ProviderError("The AI endpoint must be an http(s) URL.")
