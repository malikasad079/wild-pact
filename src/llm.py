"""Free LLM chain (same order as Margin Ledger): Groq -> OpenRouter free -> GitHub Models -> Pollinations.

No paid API. GitHub Models uses the workflow's built-in GITHUB_TOKEN (permissions: models: read).
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request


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
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
               "User-Agent": "animal-channel-auto/1.0", **(extra or {})}
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise LLMError(f"{url.split('/')[2]} HTTP {exc.code}: {exc.read()[:300]!r}") from exc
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


def _gh_cli(system: str, user: str) -> str:
    """`gh models run` with the Actions GITHUB_TOKEN (same fallback Margin Ledger uses)."""
    import shutil
    import subprocess
    gh = shutil.which("gh")
    if not gh:
        raise LLMError("gh CLI not available")
    env = {**os.environ, "GH_TOKEN": os.environ.get("GITHUB_TOKEN", "")}
    subprocess.run([gh, "extension", "install", "github/gh-models"], env=env, capture_output=True, timeout=120)
    # Prompt goes as an argument (stdin alone made `gh models run` print its usage text and exit 1).
    r = subprocess.run([gh, "models", "run", os.getenv("GITHUB_MODEL") or "openai/gpt-4.1-mini", user,
                        "--system-prompt", system, "--max-tokens", "3000"],
                       env=env, capture_output=True, text=True, timeout=240, stdin=subprocess.DEVNULL)
    if r.returncode:
        err = (r.stderr or r.stdout).strip()
        first = next((ln for ln in err.splitlines() if ln.strip()), "")
        raise LLMError(f"gh models failed: {first[:200]} ... {err[-120:]}")
    return r.stdout


def _providers():
    groq = os.getenv("GROQ_API_KEY")
    if groq:
        for model in [m for m in (os.getenv("GROQ_MODEL"),) if m] + ["openai/gpt-oss-120b", "llama-3.3-70b-versatile",
                                                                     "openai/gpt-oss-20b"]:
            yield f"groq:{model}", lambda s, u, n, m=model: _post(
                "https://api.groq.com/openai/v1/chat/completions", groq, m, s, u, n, json_mode=True)
    orr = os.getenv("OPENROUTER_API_KEY")
    if orr:
        yield "openrouter", lambda s, u, n: _post(
            "https://openrouter.ai/api/v1/chat/completions", orr, os.getenv("OPENROUTER_MODEL") or "openrouter/free",
            s, u, n, extra={"HTTP-Referer": "https://github.com/malikasad079/animal-channel-auto", "X-Title": "Wild"})
    gh = os.getenv("GITHUB_TOKEN")
    if gh:
        yield "github_models", lambda s, u, n: _post(
            "https://models.github.ai/inference/chat/completions", gh, os.getenv("GITHUB_MODEL") or "openai/gpt-4.1-mini",
            s, u, n, extra={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
        yield "github_models_cli", lambda s, u, n: _gh_cli(s, u)
    if os.getenv("ALLOW_PUBLIC_LLM", "1") == "1":
        yield "pollinations", lambda s, u, n: _post(
            "https://text.pollinations.ai/openai", "none", "openai", s, u, n)


def generate_json(system: str, user: str, max_tokens: int = 2500, validate=None) -> tuple[dict, str]:
    """Return (parsed JSON, provider). `validate(dict)` may return a list of problems to force a retry."""
    errors: list[str] = []
    for name, fn in _providers():
        tries = 3 if name == "pollinations" else 2     # last free option: give it one more rewrite
        for attempt in range(tries):
            try:
                data = extract_json(fn(system, user, max_tokens))
                problems = validate(data) if validate else []
                if problems:
                    errors.append(f"{name}: {problems[:3]}")
                    if name == "pollinations":
                        time.sleep(50)        # its free tier allows one reply per 45 s
                    user = user + "\n\nYour last draft had these problems, fix them: " + "; ".join(problems)
                    continue
                print(f"[llm] used {name}")
                return data, name
            except LLMError as exc:
                msg = str(exc)
                errors.append(f"{name}: {msg[:160]}")
                if ("429" in msg or "402" in msg or "FREE_LIMIT" in msg) and attempt == 0:
                    time.sleep(50)
                    continue
                break
    raise LLMError("no free LLM produced a valid script: " + " | ".join(errors[-8:]))
