# Wild Pact — automated wildlife channel

Channel: **Wild Pact** (`@WildPactTV`, `UCRG1tAcDhWR-qN8ndwpgWNw`), formerly "Mr Math".
Real licensed wildlife footage + varied neural narration about animals helping each other and predator vs prey.

## What runs where
| Job | Where | When (UTC) | Publishes |
|---|---|---|---|
| Daily Short (45-55 s, 1080x1920) | GitHub Actions `daily_short.yml` (or PC in PC mode) | 17:13 (+19:53 backup), after your other channels | 21:00 daily, 22:00 Fri (4-5 PM New York, 9-10 PM London) |
| Long video (9-11 min, 1920x1080) | Your PC, Task Scheduler | Sat + Mon 20:30 local | Sun + Tue 15:00 (10 AM New York) |
| Weekly competitor review | GitHub Actions `weekly_review.yml` | Mon 06:11 | `reports/weekly_DATE.md` |

Why these slots: Buffer's study of 1.8M videos found Shorts peak Thu-Sat late afternoon (Friday 4 PM best) and long-form peaks
Sunday 10 AM, then Tuesday/Monday. Videos go up as *private + publishAt*, so YouTube releases them on the minute.
The weekly review checks the leaders' best upload hours and notes if the schedule should move.

## Pipeline
`src/script.py` picks a topic (weighted by what our viewers watch), a narrative format that differs from the last 3 videos,
and a different voice, then a free LLM (Groq -> OpenRouter free -> GitHub Models -> Pollinations) writes the script.
Guards reject banned words (educational/study, gore) and enforce hook length, word count and a seamless loop ending.
`src/footage.py` pulls real clips from Pexels / Pixabay (Wikimedia Commons fallback) and never reuses a clip for 60 days.
`src/voice.py` voices each line (Edge neural voices, Kokoro fallback) with word timings; `src/render.py` cuts a new shot
every ~2.5 s, keeps the clips' natural sound under the voice, adds word-by-word captions above the Shorts UI and masters
audio to -14 LUFS. `src/upload.py` refuses to upload to any channel except Wild Pact, then the mp4 and work files are deleted.

## Monetization guardrails
* Real footage only; `containsSyntheticMedia` is false. If an AI clip is ever added, set it to true in `config/channel.json`.
* No staged rescues, distress bait or gore (YouTube's July 2026 inauthentic-content update names "animal in distress then rescued").
* Every video differs in topic, format, voice, pacing and footage; the weekly review keeps adding fresh true topics.

## Free-limit budget (shared with your other projects)
* GitHub Actions: Short ~7 min/day, review ~3 min/week. Long videos render on the PC (0 minutes). No artifacts or caches stored.
* YouTube Data API (same Google project as your other channels, 10,000 units/day shared): 1 upload (~1,600) + ~10 units/day.
* Pixabay key is shared with your other channels: max 12 searches per run, 2 s apart, 24 h cache, stops on the first "too many requests". Edge voices free.

## Setup (once)
Double-click `SETUP_WILD_PACT.bat` in `D:\Projects\Animal Helping`, choose the Wild Pact channel in the Google window.
