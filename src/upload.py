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
from datetime import datetime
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


PLAYLIST_LINE = "{PLAYLIST_LINE}"


def description(script: dict, credits: list[dict], chapters: list[tuple[float, str]] | None = None) -> str:
    """SEO description: keyword-rich first 150 characters, story, valid chapters, playlist + subscribe links,
    credits, 3 hashtags last (YouTube shows the first ones above the title)."""
    import re
    from src import seo
    pack = seo.prepare(script)
    body = "\n".join(l for l in script["description"].strip().splitlines() if not re.fullmatch(r"(\s*#\w+)+\s*", l))
    lead = str(pack.get("lead") or "").strip()
    parts = ([lead, ""] if lead else []) + [body.strip(), ""]
    funny = script.get("kind") == "funny"
    if funny:
        parts = ([f"😂 {lead}", ""] if lead else []) + [f"{'' if lead else '😂 '}{body.strip()}", "",
                 "🐾 Real animals, real footage, our own silly voice-over. 🎬", ""]
    if script.get("visual") == "illustrated":
        parts += ["Visuals are AI-generated (realistic recreations, not real footage), narrated with an AI voice. "
                  + ("The story itself is true." if script.get("kind") == "true" else
                     "Based on the real life of this species."), ""]
    elif script.get("photos"):
        from src.real import about
        parts += [f"True story. {about(script['photos'])} "
                  + ("Some scenes are AI-generated recreations. " if script.get("ai_scenes") else "")
                  + ("The film clips show other animals of the same kind." if credits else ""), ""]
    elif script.get("ai_scenes"):
        real = "" if script["ai_scenes"] == "all" else " The other clips are real footage of the same species."
        parts += [("The story is true. " if script.get("kind") == "true" else "")
                  + ("Its scenes are" if script["ai_scenes"] == "all" else "Some scenes are")
                  + " AI-generated recreations, not film of the actual animal." + real, ""]
    elif script.get("illustrative"):
        parts += [("Real research, really published. " if script.get("kind") == "pet" else "True story. ")
                  + "The clips are real footage of the same species used to illustrate it, "
                  "not film of the actual animal.", ""]
    elif script.get("kind") == "seen":
        parts += ["Real animals, real wildlife footage and true facts about the species. "
                  "The clips show different animals of the same kind.", ""]
    elif str(script.get("format", "")).startswith("story"):
        parts += ["A real species' real life journey, told as one animal's story with real wildlife footage.", ""]
    chapters = seo.valid_chapters(chapters)
    if chapters:
        parts.append("Chapters:")
        for t, name in chapters:
            parts.append(f"{int(t // 60)}:{int(t % 60):02d} {name}")
        parts.append("")
    if script.get("pet_question"):
        parts += [script["pet_question"], ""]
    elif script.get("question"):
        parts += [f"💬 {script['question']}", ""]
    if script.get("next_up"):
        parts += [f"⏭ Next story: {script['next_up']}", ""]
    if playlist_for(script):
        parts.append(PLAYLIST_LINE)          # filled with the real playlist link at upload time
    handle = str(CONFIG.get("handle", "")).lstrip("@")
    sub = f" 👉 https://www.youtube.com/@{handle}?sub_confirmation=1" if handle else ""
    parts.append(f"🔔 Subscribe to {CONFIG['name']} for a true animal story every day, and funny animals every week! 🐶🐱🦦{sub}"
                 if funny else f"🔔 Subscribe to {CONFIG['name']} for a new true animal story every day.{sub}")
    parts.append("")
    if credits:
        parts.append("Footage: " + "; ".join(sorted({f"{c['credit']} ({c['license']})" for c in credits}))[:900])
        parts.append("")
    if script.get("photos"):
        parts += ["Photos: " + "; ".join(f"{p['shows']}: {p['credit']}, {p['license']}, {p['page']}" for p in script["photos"])[:2400], ""]
    parts.append(" ".join(seo.hashtags(script) + (["#shorts"] if script["type"] == "short" else [])))
    text = "\n".join(parts)
    return re.sub(r"[<>]", "", text)[:4900]      # YouTube rejects < and > in descriptions


def tags_for(script: dict) -> list[str]:
    from src import seo
    base = CONFIG.get("funnyTags", []) if script.get("kind") == "funny" else CONFIG["baseTags"]
    return seo.tags(script, base)


def title_for(script: dict) -> str:
    from src import seo
    return str(seo.prepare(script).get("title") or script["title"])[:100].replace("<", "").replace(">", "")


taken = None          # set by pipeline.already_scheduled(): "does this slot have a video by now?"


class SlotTaken(RuntimeError):
    pass


def upload(path: Path, script: dict, desc: str, publish_at: str | None, privacy: str = "public",
           thumb: Path | None = None, captions: list | None = None, on_uploaded=None) -> str:
    from googleapiclient.http import MediaFileUpload
    from src import seo
    seo.prepare(script)
    yt = client()
    pid = playlist_id(yt, script)
    line = (f"▶ More {playlist_for(script)}: https://www.youtube.com/playlist?list={pid}" if pid else "")
    desc = desc.replace(PLAYLIST_LINE + "\n", line + "\n" if line else "").replace(PLAYLIST_LINE, line)
    title = title_for(script)
    locs = seo.localizations(script, desc)
    body = {
        "snippet": {"title": title, "description": desc, "tags": tags_for(script),
                    "categoryId": CONFIG["categoryId"], "defaultLanguage": CONFIG["language"],
                    "defaultAudioLanguage": CONFIG["language"]},
        "status": {"privacyStatus": "private" if publish_at else privacy,
                   **({"publishAt": publish_at} if publish_at else {}),
                   "selfDeclaredMadeForKids": CONFIG["madeForKids"],
                   "containsSyntheticMedia": bool(CONFIG["containsSyntheticMedia"] or script.get("synthetic"))},
        **({"localizations": locs} if locs else {}),
    }
    if taken and script.get("type") == "short" and taken():
        raise SlotTaken("this slot got a video while this one was being made; not uploaded")
    req = yt.videos().insert(part="snippet,status" + (",localizations" if locs else ""), body=body,
                             media_body=MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"upload {int(status.progress() * 100)}%")
    vid = resp["id"]
    if on_uploaded:
        on_uploaded(vid)
    print(f"Uploaded {vid}: {title} (publishAt={publish_at or privacy}, tags {len(body['snippet']['tags'])}, "
          f"languages {len(locs) + 1})")
    if thumb and Path(thumb).exists():
        set_thumbnail(yt, vid, Path(thumb), wait=script.get("type") == "short")
    add_to_playlist(yt, vid, script, pid)
    upload_captions(yt, vid, script, captions)
    if script.get("question"):
        try:   # comment from the channel (pin it in Studio; the API cannot pin)
            yt.commentThreads().insert(part="snippet", body={"snippet": {"videoId": vid, "topLevelComment": {
                "snippet": {"textOriginal": script["question"]}}}}).execute()
        except Exception as exc:  # noqa: BLE001  (comments open only after publish on some channels)
            print(f"comment skipped: {exc}")
    return vid


def set_thumbnail(yt, vid: str, thumb: Path, wait: bool = False, tries: int = 16, pause: float = 30) -> bool:
    """50 units. YouTube only takes a Short's thumbnail once the Short is processed, so `wait` asks first (1 unit each)."""
    import time
    from googleapiclient.http import MediaFileUpload
    try:
        for _ in range(tries if wait else 0):
            items = yt.videos().list(part="processingDetails", id=vid).execute().get("items", [])
            if items and items[0].get("processingDetails", {}).get("processingStatus") != "processing":
                break
            time.sleep(pause)
        yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb))).execute()
        print("thumbnail set")
        return True
    except Exception as exc:  # noqa: BLE001  (never fail an upload over a thumbnail)
        print(f"thumbnail not set: {exc}")
        return False


def playlist_for(script: dict) -> str | None:
    fmt = str(script.get("format", ""))
    if fmt.startswith("funny"):
        return CONFIG.get("playlists", {}).get("funny")
    if not fmt.startswith("story"):
        return None
    return CONFIG.get("playlists", {}).get("long" if script["type"] == "long" else script.get("kind", "true"))


def playlist_id(yt, script: dict) -> str | None:
    """The series playlist's id (created once if missing), so its link can go in the description."""
    name = playlist_for(script)
    if not name:
        return None
    try:
        resp = yt.playlists().list(part="snippet", mine=True, maxResults=50).execute()
        for p in resp.get("items", []):
            if p["snippet"]["title"] == name:
                return p["id"]
        return yt.playlists().insert(part="snippet,status", body={
            "snippet": {"title": name, "description": f"{name} from {CONFIG['name']}. "
                                                      "Real animals, real stories, a new one every day."},
            "status": {"privacyStatus": "public"}}).execute()["id"]
    except Exception as exc:  # noqa: BLE001
        print(f"playlist lookup skipped: {exc}")
        return None


def upload_captions(yt, vid: str, script: dict, cues: list | None) -> None:
    """Exact English captions from the narration (search indexes them; auto-captions can mishear names).
    Costs 400 API units, so by default only on long videos (config seo.captions: long | all | off)."""
    from src import seo
    mode = CONFIG.get("seo", {}).get("captions", "long")
    if not cues or mode == "off" or (mode == "long" and script.get("type") != "long"):
        return
    try:
        import io
        from googleapiclient.http import MediaIoBaseUpload
        media = MediaIoBaseUpload(io.BytesIO(seo.srt(cues).encode("utf-8")), mimetype="application/octet-stream",
                                  resumable=False)
        yt.captions().insert(part="snippet", body={"snippet": {
            "videoId": vid, "language": CONFIG.get("language", "en"), "name": "English", "isDraft": False}},
            media_body=media).execute()
        print(f"captions uploaded ({len(cues)} cues)")
    except Exception as exc:  # noqa: BLE001  (never fail an upload over captions)
        print(f"captions skipped: {exc}")


def add_to_playlist(yt, vid: str, script: dict, pid: str | None = None) -> None:
    """Series playlists keep viewers binge-watching (session time is a strong ranking signal)."""
    name = playlist_for(script)
    if not name:
        return
    try:
        pid = pid or playlist_id(yt, script)
        if not pid:
            return
        yt.playlistItems().insert(part="snippet", body={"snippet": {
            "playlistId": pid, "resourceId": {"kind": "youtube#video", "videoId": vid}}}).execute()
        print(f"added to playlist '{name}'")
    except Exception as exc:  # noqa: BLE001  (never fail an upload over a playlist)
        print(f"playlist skipped: {exc}")


def video_status(video_id: str) -> str:
    """uploaded | processed | failed | rejected | deleted, or 'missing' if YouTube does not know the video."""
    items = client().videos().list(part="status", id=video_id).execute().get("items", [])
    return items[0]["status"]["uploadStatus"] if items else "missing"


def scheduled_for(video_id: str) -> datetime | None:
    """When a private, scheduled video goes public; None for a public one, whose replacement needs a slot of its own.
    Raises for any other video: only those two may be replaced."""
    items = client().videos().list(part="status", id=video_id).execute().get("items", [])
    if items and items[0]["status"].get("privacyStatus") == "public":
        return None
    at = items[0]["status"].get("publishAt") if items else None
    if not at or items[0]["status"].get("privacyStatus") != "private":
        raise RuntimeError(f"{video_id} is neither scheduled nor public, nothing is replaced")
    return datetime.fromisoformat(at.replace("Z", "+00:00"))


def hold_back(video_id: str, public_too: bool = False) -> None:
    """Cancel a scheduled video's publishing: it stays on the channel as private, nothing is deleted.

    YouTube keeps the old schedule when a private video is only saved as private again (25 Dec 2026), so it is unlisted
    for a moment, which drops the schedule, and then private. A public video is only taken off the channel with
    `public_too`, which is for the owner's decision to replace it: its views stay with the hidden video."""
    import time
    yt = client()

    def status() -> dict:
        return yt.videos().list(part="status", id=video_id).execute()["items"][0]["status"]
    if status().get("privacyStatus") == "public" and not public_too:
        raise RuntimeError(f"{video_id} is already public, left as it is")
    try:
        if status().get("publishAt"):
            _set_privacy(yt, video_id, "unlisted")
    finally:
        _set_privacy(yt, video_id, "private")
    for wait in (0, 3, 10):                                  # YouTube may answer with the old state for a moment
        time.sleep(wait)
        left = status()
        if not left.get("publishAt") and left.get("privacyStatus") == "private":
            print(f"[upload] {video_id} will not go public any more (kept as private)")
            return
    raise RuntimeError(f"{video_id} is still {left.get('privacyStatus')}, scheduled for {left.get('publishAt')}: "
                       "set it to private by hand in YouTube Studio")


def _set_privacy(yt, video_id: str, privacy: str) -> None:
    yt.videos().update(part="status", body={"id": video_id, "status": {
        "privacyStatus": privacy, "selfDeclaredMadeForKids": CONFIG["madeForKids"]}}).execute()


def published_since(hours: float, max_seconds: int, min_seconds: int = 0) -> list[dict]:
    """Our uploads (incl. scheduled) published today/within `hours`, between min_seconds and max_seconds long."""
    import re
    from datetime import datetime, timedelta, timezone
    yt = client()
    up = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"][
        "relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="contentDetails", playlistId=up, maxResults=50).execute().get("items", [])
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
        if min_seconds <= secs <= max_seconds and (t.date() == now.date() or abs((t - now).total_seconds()) < hours * 3600):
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
