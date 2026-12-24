"""LLM providers for the AI Prompt Rewriter: local LM Studio plus the cloud
APIs Prompt Enhancer / Style Randomizer already use (OpenRouter, Gemini, Groq,
Anthropic). Adapted from PromptEnhancer/providers.py — copied, not shared, like
every other module these apps have in common — with two additions:

* LM Studio as a provider (no key; models from its own /api/v0 list, which
  says which ones are vision models).
* Pictures. Messages are built OpenAI-style, a user turn being either a string
  or a list of {"type": "text"} / {"type": "image_url"} parts with a data: URL.
  Gemini and Anthropic want their own shapes, so _to_gemini/_to_anthropic
  translate. list_models() reports per model whether it can see images
  (True / False / None = unknown).

API keys live in api_keys.json next to the app (gitignored, never copied with
the settings), beside the RunPod key.
"""

from __future__ import annotations

import json

import requests

from config import app_dir

KEY_FILE_NAME = "api_keys.json"

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
GEMINI_URL_TMPL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_MODELS_URL = "https://api.anthropic.com/v1/models"
ANTHROPIC_VERSION = "2023-06-01"
APP_TITLE = "ComfyUI Video Creator Multi"

LOCAL = "lmstudio"
PROVIDERS = {
    LOCAL: {
        "label": "LM Studio (local)",
        "key": "",
        "hint": "Runs on this PC with whatever LM Studio has — free, nothing leaves the machine.",
    },
    "openrouter": {
        "label": "OpenRouter",
        "key": "openrouter_api_key",
        "hint": "openrouter.ai/keys — every model is listed with its price; paid ones use the "
                "account's credit (shown after Fetch Models). Tick 'Free models only' for just "
                "the :free ones (about 20 requests a minute; 50 a day, or 1000 once the account "
                "has bought $10 of credit).",
    },
    "gemini": {
        "label": "Google Gemini",
        "key": "gemini_api_key",
        "hint": "aistudio.google.com/apikey — generous free tier; every Gemini model can see pictures.",
    },
    "groq": {
        "label": "Groq",
        "key": "groq_api_key",
        "hint": "console.groq.com/keys — free and very fast; only a few models can see pictures.",
    },
    "anthropic": {
        "label": "Anthropic (Claude)",
        "key": "anthropic_api_key",
        "hint": "console.anthropic.com — paid API, no free tier.",
    },
}
KEY_FIELDS = [p["key"] for p in PROVIDERS.values() if p["key"]]


class LLMError(Exception):
    pass


# ---------------------------------------------------------------------- #
# Keys
# ---------------------------------------------------------------------- #

def _key_file():
    return app_dir() / KEY_FILE_NAME


def load_keys() -> dict:
    try:
        with open(_key_file(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_keys(updates: dict) -> None:
    """Merge into api_keys.json — the RunPod key in the same file is kept."""
    data = load_keys()
    for k, v in updates.items():
        v = (v or "").strip()
        if v:
            data[k] = v
        else:
            data.pop(k, None)
    with open(_key_file(), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def api_key(provider: str) -> str:
    field = PROVIDERS.get(provider, {}).get("key", "")
    return (load_keys().get(field) or "").strip() if field else ""


# ---------------------------------------------------------------------- #
# Helpers
# ---------------------------------------------------------------------- #

def _error_detail(resp: requests.Response) -> str:
    try:
        data = resp.json()
        err = data.get("error", {})
        if isinstance(err, dict):
            return err.get("message", "") or str(data)[:300]
        return str(err)[:300]
    except ValueError:
        return resp.text[:300]


def _raise_for(resp: requests.Response, provider: str):
    if resp.status_code < 400:
        return
    detail = _error_detail(resp)
    if resp.status_code == 429:
        raise LLMError(
            f"{PROVIDERS[provider]['label']} says: too many requests (429). {detail}\n\n"
            "Free (:free) models are rate limited — wait a minute, or pick another model. "
            "On OpenRouter a 402 / 'insufficient credits' means the account needs topping up.")
    if resp.status_code == 402:
        raise LLMError(f"{PROVIDERS[provider]['label']}: not enough credit (402). {detail}\n\n"
                       "Top up at openrouter.ai/credits, or pick a :free model.")
    if resp.status_code == 401:
        raise LLMError(f"{PROVIDERS[provider]['label']} doesn't accept this API key (401: {detail}). "
                       "It was probably deleted or belongs to another account — make a new one and paste it "
                       "in Settings → AI Prompt Rewriter.")
    if resp.status_code in (401, 403):
        raise LLMError(f"{PROVIDERS[provider]['label']} refused the API key ({resp.status_code}): {detail}")
    raise LLMError(f"{PROVIDERS[provider]['label']} rejected the request ({resp.status_code}): {detail}")


def _post(url: str, provider: str, timeout: int, **kw) -> dict:
    try:
        resp = requests.post(url, timeout=timeout, **kw)
    except requests.exceptions.Timeout as e:
        raise LLMError(f"{PROVIDERS[provider]['label']} didn't answer within {timeout}s.") from e
    except requests.RequestException as e:
        where = "LM Studio — is it running?" if provider == LOCAL else PROVIDERS[provider]["label"]
        raise LLMError(f"Can't reach {where} ({type(e).__name__})") from e
    _raise_for(resp, provider)
    try:
        return resp.json()
    except ValueError as e:
        raise LLMError(f"{PROVIDERS[provider]['label']} sent back something that isn't JSON: {e}") from e


def _get(url: str, provider: str, **kw) -> dict:
    try:
        resp = requests.get(url, timeout=20, **kw)
    except requests.RequestException as e:
        where = "LM Studio — is it running?" if provider == LOCAL else PROVIDERS[provider]["label"]
        raise LLMError(f"Can't reach {where} ({type(e).__name__})") from e
    _raise_for(resp, provider)
    try:
        return resp.json()
    except ValueError as e:
        raise LLMError(f"Not JSON: {e}") from e


def _split_data_url(url: str) -> tuple[str, str]:
    """data:image/jpeg;base64,XXXX -> ('image/jpeg', 'XXXX')."""
    head, _, data = url.partition(",")
    mime = head[5:].split(";", 1)[0] if head.startswith("data:") else "image/jpeg"
    return mime or "image/jpeg", data


def _parts(content) -> list[dict]:
    return [{"type": "text", "text": content}] if isinstance(content, str) else list(content)


def _system_and_turns(messages: list[dict]) -> tuple[str, list[dict]]:
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    return system, [m for m in messages if m["role"] != "system"]


# ---------------------------------------------------------------------- #
# Chat
# ---------------------------------------------------------------------- #

def _chat_openai_style(provider, url, model, messages, key, timeout, max_tokens, temperature):
    headers = {"content-type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if provider == "openrouter":
        headers["X-Title"] = APP_TITLE
    data = _post(url, provider, timeout, headers=headers, json={
        "model": model, "messages": messages,
        "temperature": temperature, "max_tokens": max_tokens,
    })
    try:
        choice = data["choices"][0]
        msg = choice.get("message") or {}
    except (KeyError, IndexError, TypeError) as e:
        err = data.get("error") if isinstance(data, dict) else None
        if err:      # OpenRouter can return 200 with an error body when the upstream fails
            raise LLMError(f"{PROVIDERS[provider]['label']}: {err.get('message', err) if isinstance(err, dict) else err}") from e
        raise LLMError(f"Unexpected response shape: {e}") from e
    reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
    return (msg.get("content") or ""), reasoning, choice.get("finish_reason") or ""


def _chat_gemini(model, messages, key, timeout, max_tokens, temperature):
    system, turns = _system_and_turns(messages)
    contents = []
    for m in turns:
        parts = []
        for p in _parts(m["content"]):
            if p["type"] == "text":
                parts.append({"text": p["text"]})
            elif p["type"] == "image_url":
                mime, b64 = _split_data_url(p["image_url"]["url"])
                parts.append({"inline_data": {"mime_type": mime, "data": b64}})
        contents.append({"role": "model" if m["role"] == "assistant" else "user", "parts": parts})
    body = {"contents": contents,
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature}}
    if system:
        body["system_instruction"] = {"parts": [{"text": system}]}
    data = _post(GEMINI_URL_TMPL.format(model=model), "gemini", timeout, params={"key": key}, json=body)
    cands = data.get("candidates") or []
    if not cands:
        reason = (data.get("promptFeedback") or {}).get("blockReason", "")
        raise LLMError("Gemini gave no answer" + (f" (blocked: {reason})" if reason else "") + ".")
    parts = (cands[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    finish = "length" if cands[0].get("finishReason") == "MAX_TOKENS" else cands[0].get("finishReason", "")
    return text, "", finish


def _chat_anthropic(model, messages, key, timeout, max_tokens, temperature):
    system, turns = _system_and_turns(messages)
    out = []
    for m in turns:
        blocks = []
        for p in _parts(m["content"]):
            if p["type"] == "text":
                blocks.append({"type": "text", "text": p["text"]})
            elif p["type"] == "image_url":
                mime, b64 = _split_data_url(p["image_url"]["url"])
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}})
        out.append({"role": m["role"], "content": blocks})
    data = _post(ANTHROPIC_URL, "anthropic", timeout, headers={
        "x-api-key": key, "anthropic-version": ANTHROPIC_VERSION, "content-type": "application/json",
    }, json={"model": model, "max_tokens": max_tokens, "temperature": temperature,
             "system": system, "messages": out})
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    finish = "length" if data.get("stop_reason") == "max_tokens" else data.get("stop_reason", "")
    return text, "", finish


def chat(provider: str, model: str, messages: list[dict], *, api_key: str = "", base_url: str = "",
         timeout: int = 600, max_tokens: int = 4000, temperature: float = 0.7) -> tuple[str, str, str]:
    """Send OpenAI-style messages; returns (text, reasoning, finish_reason).
    finish_reason is normalised so 'length' means it ran out of tokens."""
    if provider not in PROVIDERS:
        raise LLMError(f"Unknown provider '{provider}'")
    if provider != LOCAL and not api_key.strip():
        raise LLMError(f"No {PROVIDERS[provider]['label']} API key — add it in Settings → AI Prompt Rewriter.")
    if provider == LOCAL:
        if not base_url.strip():
            raise LLMError("Set the LM Studio URL in Settings first.")
        url = base_url.strip().rstrip("/") + "/chat/completions"
        return _chat_openai_style(provider, url, model, messages, "", timeout, max_tokens, temperature)
    if provider == "openrouter":
        return _chat_openai_style(provider, OPENROUTER_URL, model, messages, api_key, timeout, max_tokens, temperature)
    if provider == "groq":
        return _chat_openai_style(provider, GROQ_URL, model, messages, api_key, timeout, max_tokens, temperature)
    if provider == "gemini":
        return _chat_gemini(model, messages, api_key, timeout, max_tokens, temperature)
    return _chat_anthropic(model, messages, api_key, timeout, max_tokens, temperature)


# ---------------------------------------------------------------------- #
# Model lists: (model id, label, can see pictures: True/False/None)
# ---------------------------------------------------------------------- #

def _lmstudio_models(base_url: str) -> list[tuple[str, str, bool | None]]:
    base = base_url.strip().rstrip("/")
    root = base[:-3] if base.endswith("/v1") else base
    try:                                   # LM Studio's own list says llm / vlm
        data = _get(root + "/api/v0/models", LOCAL)
        out = [(m["id"], m["id"], m.get("type") == "vlm")
               for m in data.get("data", []) if m.get("id") and m.get("type") in ("llm", "vlm")]
        if out:
            return sorted(out)
    except LLMError:
        pass
    data = _get(base + "/models", LOCAL)
    return sorted((m["id"], m["id"], None) for m in data.get("data", []) if m.get("id"))


# OpenRouter prices from the last model fetch: id -> ($ per input token, $ per output token)
PRICES: dict[str, tuple[float, float]] = {}

# Rough size of one rewriter request: the guide-embedded system prompt (~16k
# characters for I2VA) + the premise/instructions, a 1024 px picture, and a
# full six-field answer. Only used for the cost estimate shown in Settings.
EST_IN_TOKENS = 5200
EST_IMAGE_TOKENS = 1100
EST_OUT_TOKENS = 1000


def _price(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def price_text(model_id: str) -> str:
    if model_id not in PRICES:
        return ""
    i, o = PRICES[model_id]
    if i == 0 and o == 0:
        return "free"
    return f"${i * 1e6:.2f} / ${o * 1e6:.2f} per M tokens"


def estimate_cost(model_id: str, with_image: bool) -> float | None:
    """Dollars for one prompt with this model, or None when the price is unknown."""
    if model_id not in PRICES:
        return None
    i, o = PRICES[model_id]
    tokens_in = EST_IN_TOKENS + (EST_IMAGE_TOKENS if with_image else 0)
    return tokens_in * i + EST_OUT_TOKENS * o


def _openrouter_models(key: str, free_only: bool = False) -> list[tuple[str, str, bool | None]]:
    headers = {"Authorization": f"Bearer {key}"} if key.strip() else {}
    data = _get(OPENROUTER_MODELS_URL, "openrouter", headers=headers)
    out = []
    for m in data.get("data", []):
        mid = m.get("id", "")
        if not mid or mid.endswith(":batch"):
            continue                       # batch-API variants can't answer a chat request
        pricing = m.get("pricing") or {}
        p_in, p_out = _price(pricing.get("prompt")), _price(pricing.get("completion"))
        if p_in < 0 or p_out < 0:
            continue                       # "-1" = variable/router pricing
        is_free = mid.endswith(":free") or (p_in == 0 and p_out == 0)
        if free_only and not is_free:
            continue
        arch = m.get("architecture") or {}
        if set(arch.get("output_modalities") or ["text"]) != {"text"}:
            continue                       # music / image generators (Lyria …), not writers
        PRICES[mid] = (p_in, p_out)
        mods = arch.get("input_modalities") or []
        name = m.get("name", mid)
        out.append((mid, f"{name} — {price_text(mid)}", "image" in mods))
    return sorted(out)


def openrouter_credits(key: str) -> tuple[float, float]:
    """(credit bought, credit used) in dollars for the account behind the key."""
    data = _get("https://openrouter.ai/api/v1/credits", "openrouter",
                headers={"Authorization": f"Bearer {key}"}).get("data") or {}
    return _price(data.get("total_credits")), _price(data.get("total_usage"))


def _gemini_models(key: str):
    data = _get(GEMINI_MODELS_URL, "gemini", params={"key": key, "pageSize": 1000})
    out = []
    for m in data.get("models", []):
        if "generateContent" not in m.get("supportedGenerationMethods", []):
            continue
        name = m.get("name", "")
        mid = name.split("/", 1)[1] if "/" in name else name
        out.append((mid, m.get("displayName", mid), mid.startswith("gemini")))
    return out


def _groq_models(key: str):
    data = _get(GROQ_MODELS_URL, "groq", headers={"Authorization": f"Bearer {key}"})
    out = []
    for m in data.get("data", []):
        mid = m.get("id", "")
        vision = "vision" in mid or "llama-4" in mid
        out.append((mid, mid, vision))
    return sorted(out)


def _anthropic_models(key: str):
    data = _get(ANTHROPIC_MODELS_URL, "anthropic",
                headers={"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION})
    return [(m["id"], m.get("display_name", m["id"]), True) for m in data.get("data", [])]


def list_models(provider: str, *, api_key: str = "", base_url: str = "",
                free_only: bool = False) -> list[tuple[str, str, bool | None]]:
    if provider == LOCAL:
        return _lmstudio_models(base_url)
    if provider == "openrouter":
        return _openrouter_models(api_key, free_only)   # the list itself needs no key
    if not api_key.strip():
        raise LLMError(f"No {PROVIDERS[provider]['label']} API key — add it first.")
    if provider == "gemini":
        return _gemini_models(api_key)
    if provider == "groq":
        return _groq_models(api_key)
    if provider == "anthropic":
        return _anthropic_models(api_key)
    raise LLMError(f"Unknown provider '{provider}'")


# ---------------------------------------------------------------------- #
# Keys already saved by the sibling apps
# ---------------------------------------------------------------------- #

SIBLING_CONFIGS = [
    ("Prompt Enhancer", r"P:\Apps\AICoded\Prompt Enhancer\main_config.json"),
    ("Style Randomizer", r"P:\Apps\AICoded\ComfyUI Style Randomizer\csr_config.json"),
]


def keys_from_siblings() -> tuple[dict, list[str]]:
    """Every provider key found in the other apps' settings (first found wins),
    and the names of the apps they came from."""
    found, sources = {}, []
    for name, path in SIBLING_CONFIGS:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        took = False
        for field in KEY_FIELDS:
            v = (data.get(field) or "").strip() if isinstance(data.get(field), str) else ""
            if v and field not in found:
                found[field] = v
                took = True
        if took:
            sources.append(name)
    return found, sources
