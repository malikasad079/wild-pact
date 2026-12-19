"""YouTube Data API v3 upload, locked to this channel.

Secrets (GitHub Actions): CLIENT_SECRET_JSON and TOKEN_JSON (base64). Locally: credentials/*.json.
Videos are uploaded private with publishAt, so YouTube itself releases them at the peak-traffic minute
even if GitHub's scheduler runs late.
"""
from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

from src.common import CONFIG, ROOT

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]
CRED = ROOT / "credentials"


def _secret(env: str, file: str) -> dict | None:
    raw = os.getenv(env)
    if raw:
        try:
            return json.loads(base64.b64decode(raw).decode())
        except ValueError:
            return json.loads(raw)
    p = CRED / file
    return json.loads(p.read_text()) if p.exists() else None


def client():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    tok = _secret("TOKEN_JSON", "token.json")
    if not tok:
        raise RuntimeError("no YouTube token (run scripts\\reauth.bat on the PC)")
    creds = Credentials.from_authorized_user_info(tok, scopes=tok.get("scopes") or SCOPES)
    if not creds.valid:
        creds.refresh(Request())
        if not os.getenv("TOKEN_JSON"):
            (CRED / "token.json").write_text(creds.to_json())
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    me = yt.channels().list(part="id,snippet", mine=True).execute()["items"][0]
    if me["id"] != CONFIG["channelId"]:
        raise RuntimeError(f"WRONG CHANNEL: token is for '{me['snippet']['title']}' ({me['id']}), "
                           f"expected {CONFIG['channelId']}. Nothing uploaded.")
    return yt


def description(script: dict, credits: list[dict], chapters: list[tuple[float, str]] | None = None) -> str:
    import re
    body = "\n".join(l for l in script["description"].strip().splitlines() if not re.fullmatch(r"(\s*#\w+)+\s*", l))
    parts = [body.strip(), ""]
    funny = script.get("kind") == "funny"
    if funny:
        parts = [f"😂 {body.strip()}", "",
                 "🐾 Real animals, real footage, our own silly voice-over. New funny animal Short every day! 🎬", ""]
    if script.get("visual") == "illustrated":
        parts += ["Visuals are AI-generated (realistic recreations, not real footage), narrated with an AI voice. "
                  + ("The story itself is true." if script.get("kind") == "true" else
                     "Based on the real life of this species."), ""]
    elif script.get("illustrative"):
        parts += ["True story. The clips are real wildlife footage of the same species used to illustrate it, "
                  "not film of the actual animal.", ""]
    elif str(script.get("format", "")).startswith("story"):
        parts += ["A real species' real life journey, told as one animal's story with real wildlife footage.", ""]
    if chapters:
        for t, name in chapters:
            parts.append(f"{int(t // 60)}:{int(t % 60):02d} {name}")
        parts.append("")
    if script.get("pet_question"):
        parts += [script["pet_question"], ""]
    elif script.get("question"):
        parts += [f"💬 {script['question']}", ""]
    parts.append(f"🔔 Subscribe to {CONFIG['name']} for a funny animal Short and a true animal story every day! 🐶🐱🦦"
                 if funny else f"🔔 Subscribe to {CONFIG['name']} for a new true animal story every day.")
    parts.append("")
    parts.append("Footage: " + "; ".join(sorted({f"{c['credit']} ({c['license']})" for c in credits}))[:900])
    tags = script.get("hashtags") or (["#funnyanimals", "#funnypets", "#animals"] if funny
                                      else ["#wildlife", "#animals", "#nature"])
    parts += ["", " ".join(tags[:3] + (["#shorts"] if script["type"] == "short" else []))]
    return "\n".join(parts)[:4900]


def tags_for(script: dict) -> list[str]:
    seen, out, total = set(), [], 0
    base = CONFIG.get("funnyTags", []) if script.get("kind") == "funny" else CONFIG["baseTags"]
    for t in (script.get("tags") or []) + base:
        t = str(t).strip().lstrip("#").lower()
        if t and t not in seen and total + len(t) + 1 < 480:
            seen.add(t)
            out.append(t)
            total += len(t) + 1
    return out


def upload(path: Path, script: dict, desc: str, publish_at: str | None, privacy: str = "public",
           thumb: Path | None = None) -> str:
    from googleapiclient.http import MediaFileUpload
    yt = client()
    body = {
        "snippet": {"title": script["title"][:100], "description": desc, "tags": tags_for(script),
                    "categoryId": CONFIG["categoryId"], "defaultLanguage": CONFIG["language"],
                    "defaultAudioLanguage": CONFIG["language"]},
        "status": {"privacyStatus": "private" if publish_at else privacy,
                   **({"publishAt": publish_at} if publish_at else {}),
                   "selfDeclaredMadeForKids": CONFIG["madeForKids"],
                   "containsSyntheticMedia": bool(CONFIG["containsSyntheticMedia"] or script.get("synthetic"))},
    }
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"upload {int(status.progress() * 100)}%")
    vid = resp["id"]
    print(f"Uploaded {vid}: {script['title']} (publishAt={publish_at or privacy})")
    if thumb and Path(thumb).exists():
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb))).execute()
        except Exception as exc:  # noqa: BLE001  (needs a verified channel)
            print(f"thumbnail not set: {exc}")
    add_to_playlist(yt, vid, script)
    if script.get("question"):
        try:   # comment from the channel (pin it in Studio; the API cannot pin)
            yt.commentThreads().insert(part="snippet", body={"snippet": {"videoId": vid, "topLevelComment": {
                "snippet": {"textOriginal": script["question"]}}}}).execute()
        except Exception as exc:  # noqa: BLE001  (comments open only after publish on some channels)
            print(f"comment skipped: {exc}")
    return vid


def playlist_for(script: dict) -> str | None:
    fmt = str(script.get("format", ""))
    if fmt.startswith("funny"):
        return CONFIG.get("playlists", {}).get("funny")
    if not fmt.startswith("story"):
        return None
    return CONFIG.get("playlists", {}).get("long" if script["type"] == "long" else script.get("kind", "true"))


def add_to_playlist(yt, vid: str, script: dict) -> None:
    """Series playlists keep viewers binge-watching (session time is a strong ranking signal)."""
    name = playlist_for(script)
    if not name:
        return
    try:
        pid = None
        resp = yt.playlists().list(part="snippet", mine=True, maxResults=50).execute()
        for p in resp.get("items", []):
            if p["snippet"]["title"] == name:
                pid = p["id"]
        if not pid:
            pid = yt.playlists().insert(part="snippet,status", body={
                "snippet": {"title": name, "description": f"{name} from {CONFIG['name']}. "
                                                          "Real animals, real stories, a new one every day."},
                "status": {"privacyStatus": "public"}}).execute()["id"]
        yt.playlistItems().insert(part="snippet", body={"snippet": {
            "playlistId": pid, "resourceId": {"kind": "youtube#video", "videoId": vid}}}).execute()
        print(f"added to playlist '{name}'")
    except Exception as exc:  # noqa: BLE001  (never fail an upload over a playlist)
        print(f"playlist skipped: {exc}")


def published_since(hours: float, max_seconds: int) -> list[dict]:
    """Our uploads (incl. scheduled) whose publish time is today/within `hours`, shorter than max_seconds."""
    import re
    from datetime import datetime, timedelta, timezone
    yt = client()
    up = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"][
        "relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="contentDetails", playlistId=up, maxResults=15).execute().get("items", [])
    ids = [i["contentDetails"]["videoId"] for i in items]
    if not ids:
        return []
    now = datetime.now(timezone.utc)
    out = []
    for v in yt.videos().list(part="contentDetails,snippet,status", id=",".join(ids)).execute().get("items", []):
        when = v["status"].get("publishAt") or v["snippet"]["publishedAt"]
        t = datetime.fromisoformat(when.replace("Z", "+00:00"))
        m = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", v["contentDetails"]["duration"])
        secs = sum(int(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1))) if m else 10 ** 6
        if secs <= max_seconds and (t.date() == now.date() or abs((t - now).total_seconds()) < hours * 3600):
            out.append({"id": v["id"], "title": v["snippet"]["title"], "when": when})
    return out


def auth_setup() -> None:
    """Run on the PC once: browser opens, pick the animal channel, Allow."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    cs = _secret("CLIENT_SECRET_JSON", "client_secret.json")
    if not cs:
        sys.exit("Put client_secret.json in credentials\\ first (same Google Cloud project as Margin Ledger).")
    flow = InstalledAppFlow.from_client_config(cs, SCOPES)
    creds = flow.run_local_server(port=8090, open_browser=True, prompt="consent",
                                  authorization_prompt_message="Pick the ANIMAL channel in the Google window.")
    CRED.mkdir(exist_ok=True)
    (CRED / "token.json").write_text(creds.to_json())
    print("token saved")


if __name__ == "__main__":
    if "--auth-setup" in sys.argv:
        auth_setup()
    elif "--whoami" in sys.argv:
        client()
        print("OK: token belongs to", CONFIG["name"], CONFIG["channelId"])
