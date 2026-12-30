"""Free LLM chain: Groq -> Cloudflare Workers AI -> Google Gemini -> Groq (small model) -> OpenRouter free -> Pollinations (keyed, then anonymous). No paid API."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request


GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
# Free of charge. Tested with our key on 30 Dec 2026: Flash-Lite answered every time in 3 to 5 seconds, while 3.8 Flash,
# 3.6 Flash and 4 Hydrogen were overloaded, silent or at their free limit after a few questions.
GEMINI = "gemini-3.5-flash-lite"


class LLMError(RuntimeError):
    pass


def extract_json(raw: str) -> dict:
    raw = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S)
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M)
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise LLMError("no JSON object in reply")
    try:
        return json.loads(raw[start:end + 1])
    except ValueError as exc:
        raise LLMError(f"bad JSON: {exc}") from exc


def _post(url: str, key: str, model: str, system: str, user: str, max_tokens: int,
          extra: dict | None = None, json_mode: bool = False) -> str:
    payload = {"model": model, "temperature": 0.85, "max_tokens": max_tokens,
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if "gpt-oss" in model:
        payload["reasoning_effort"] = "low"
        payload["max_tokens"] = max_tokens + 1500
    if model == GEMINI:                             # it always thinks a little, and that counts as output
        payload.pop("temperature")                  # Google: leave it at its default for these models
        payload.update(reasoning_effort="low", max_tokens=max_tokens + 3000)
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
               "User-Agent": "animal-channel-auto/1.0", **(extra or {})}
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read()
        spent = " (limit per day)" if exc.code == 429 and b"PerDay" in detail else ""      # Google names it at the end
        raise LLMError(f"{url.split('/')[2]} HTTP {exc.code}{spent}: {detail[:600]!r}") from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise LLMError(f"{url.split('/')[2]}: {exc}") from exc
    try:
        body = json.loads(raw) if raw.strip() else {}
    except ValueError as exc:     # e.g. an HTML error page with status 200: show it so the log says why
        raise LLMError(f"{url.split('/')[2]}: non-JSON reply {raw[:200]!r}") from exc
    try:
        return str(body["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError("unexpected reply shape") from exc


def _providers():
    groq = os.getenv("GROQ_API_KEY")
    if groq:
        for model in [m for m in (os.getenv("GROQ_MODEL"),) if m] + ["openai/gpt-oss-120b"]:
            yield f"groq:{model}", lambda s, u, n, m=model: _post(
                "https://api.groq.com/openai/v1/chat/completions", groq, m, s, u, n, json_mode=True)
    acc, tok = (os.getenv(k, "").strip() for k in ("CF_ACCOUNT_ID", "CF_API_TOKEN"))
    if acc and tok:                                 # the same writer on Cloudflare's free allowance when Groq's day is used up
        yield "cloudflare:gpt-oss-120b", lambda s, u, n: _post(
            f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/v1/chat/completions", tok,
            "@cf/openai/gpt-oss-120b", s, u, n)
    gem = os.getenv("GEMINI_API_KEY", "").strip()
    if gem:                                         # backup: only asked when the two above have nothing left or fail
        yield f"gemini:{GEMINI}", lambda s, u, n: _post(GEMINI_URL, gem, GEMINI, s, u, n, json_mode=True)
    if groq:                                        # smaller and weaker: scripts and checks only as a later choice
        yield "groq:openai/gpt-oss-20b", lambda s, u, n: _post(
            "https://api.groq.com/openai/v1/chat/completions", groq, "openai/gpt-oss-20b", s, u, n, json_mode=True)
    orr = os.getenv("OPENROUTER_API_KEY")
    if orr:
        yield "openrouter", lambda s, u, n: _post(
            "https://openrouter.ai/api/v1/chat/completions", orr, os.getenv("OPENROUTER_MODEL") or "openrouter/free",
            s, u, n, extra={"HTTP-Referer": "https://github.com/malikasad079/animal-channel-auto", "X-Title": "Wild"})
    # GitHub Models was retired by GitHub on 30 Jul 2026 (its endpoint now just answers "OK"), so it is gone.
    pk = os.getenv("POLLINATIONS_API_KEY")          # optional free key from enter.pollinations.ai
    if pk:
        for model in ("openai", "openai-fast", "mistral"):
            yield f"pollinations_key:{model}", lambda s, u, n, m=model: _post(
                "https://gen.pollinations.ai/v1/chat/completions", pk, m, s, u, n)
    if os.getenv("ALLOW_PUBLIC_LLM", "1") == "1":
        # anonymous legacy endpoint; on 15 Dec 2026 its "openai" alias broke, so try other free models too
        for model in ("openai",):       # the only model the anonymous Classic API serves
            yield f"pollinations:{model}", lambda s, u, n, m=model: _post(
                "https://text.pollinations.ai/openai", "none", m, s, u, n)


DAILY = re.compile(r"per day|daily free allocation", re.I)     # Groq's and Cloudflare's words for "nothing left today"
REST = 15 * 60                      # a free day's limit frees up bit by bit: ask again after this many seconds
DRAFT_CHARS = 5000                  # a longer reply (17 translations) is not sent back: tokens are limited too
_used_up: dict[str, tuple[float, str]] = {}


def generate_json(system: str, user: str, max_tokens: int = 2500, validate=None) -> tuple[dict, str]:
    """Return (parsed JSON, provider). `validate(dict)` may return a list of problems to force a retry."""
    errors: list[str] = []
    task = user
    for name, fn in _providers():
        since, why = _used_up.get(name, (0.0, ""))
        if why and time.time() - since < REST:      # its day is used up: asking for every line of work only wastes time
            errors.append(f"{name}: {why}")
            continue
        tries = 3 if name.startswith("pollinations") else 2     # last free option: give it one more rewrite
        for attempt in range(tries):
            try:
                data = extract_json(fn(system, user, max_tokens))
                problems = validate(data) if validate else []
                if problems:
                    errors.append(f"{name}: {problems[:3]}")
                    if name.startswith("pollinations"):
                        time.sleep(50)        # its free tier allows one reply per 45 s
                    # the draft itself goes along: without it the writer started over and made the same mistake again
                    draft = json.dumps(data, ensure_ascii=False)
                    user = task + (f"\n\nYour last draft:\n{draft}" if len(draft) <= DRAFT_CHARS else "") \
                        + "\n\nYour last draft had these problems, fix them and keep the rest: " + "; ".join(problems)
                    continue
                print(f"[llm] used {name}")
                return data, name
            except LLMError as exc:
                msg = str(exc)
                errors.append(f"{name}: {msg[:260]}")
                if DAILY.search(msg):
                    _used_up[name] = (time.time(), msg[:260])
                    break
                if any(k in msg for k in ("429", "402", "503", "FREE_LIMIT", "at its limit")) and attempt < tries - 1:
                    time.sleep(50)
                    continue
                break
    raise LLMError("no free LLM produced a valid script: " + " | ".join(errors[-8:]))
