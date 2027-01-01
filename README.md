# Wild Pact — automated wildlife channel

Channel: **Wild Pact** (`@WildPactTV`, `UCRG1tAcDhWR-qN8ndwpgWNw`), formerly "Mr Math".
Real licensed wildlife footage + varied neural narration about animals helping each other and predator vs prey.

## What runs where
| Job | Where | When (UTC) | Publishes |
|---|---|---|---|
| Funny animal Short (22-30 s) | Same `daily_short.yml` run, after the story Short | 16:00 Fri, from 11 Jan 2027 Mon + Wed + Fri again (11 AM New York, 4 PM London), uploaded a day ahead |
| Daily Short (45-55 s, 1080x1920) | GitHub Actions `daily_short.yml` | 17:13 (+19:53 backup, +11:13 makes up a missed one), after your other channels | 21:00 daily, 22:00 Fri (4-5 PM New York, 9-10 PM London) |
| Long video plan (script, clips, SEO) | GitHub Actions `long_plan.yml` | Fri + Sun 08:37 | `data/long_plans/` |
| Long video (8-11 min, 1920x1080) | Your PC, Task Scheduler | Fri-Mon 20:30 local, or when the PC is next on | Sun + Tue 15:00 (10 AM New York) |
| Review of every video | GitHub Actions `video_review.yml`, started by the PC (`run_review.py`) | every night 23:00 Stockholm; GitHub's own schedule is the backup | `reports/videos.md` |
| Weekly competitor review | GitHub Actions `weekly_review.yml`, started the same way | Sunday night 23:00 Stockholm | `reports/weekly_DATE.md` |

Why these slots: Buffer's study of 1.8M videos found Shorts peak Thu-Sat late afternoon (Friday 4 PM best) and long-form peaks
Sunday 10 AM, then Tuesday/Monday. Videos go up as *private + publishAt*, so YouTube releases them on the minute.
The weekly review checks the leaders' best upload hours and notes if the schedule should move.

**Weekly plan: 2 long videos + 7 story Shorts + 1 funny Short (3 from 11 Jan 2027, `schedule.funnyDaysFrom`).** Since 28 Dec 2026
the stories are true rescues and heroes: 13 are ready in `studio/queue/`.
Two wait in `studio/waiting/` because a child is the victim of a crime in them (missing girl, abandoned baby): YouTube limits ads
on such topics. Only long videos earn the watch hours monetization needs;
Shorts watched in the feed don't count. Days are `schedule.longDays` and `schedule.funnyDays` in `config/channel.json`.
Next step: a third long video on Thursday, once 4 in a row have published cleanly.

## Story mode (default since Dec 2026)
Every Short is now ONE animal story with an arc (hook -> setup -> struggle -> turn -> payoff), not a fact list.
* `content/stories.json`: 32 seeds. `true` = a real, documented animal (Hachiko, Togo, Wisdom, Binti Jua...) and the
  script may only use the facts listed. `journey` = a real species' real life challenge (salmon run, emperor penguin dad).
  The weekly review adds new seeds to `data/fresh_stories.json`.
* `src/story.py` writes the script, then a second LLM pass scores it like a strict editor (hook, arc, emotion, title,
  accuracy, invented details, policy risks). Below 8/8/7/8, or any invented detail or policy risk, it is rewritten
  (2 drafts max; a story that still carries a policy risk is dropped for another one).
* True stories show "TRUE STORY / Illustrative footage" on screen for 4 s and say so in the description, because the
  clips are real footage of the same species, not of that exact animal. No AI visuals, so `containsSyntheticMedia` stays false.
* Videos go into series playlists ("True Animal Stories", "Wild Journeys") so viewers binge.
* Long videos are 5-7 true stories, one chapter each.
* Manual run: Actions -> daily Short -> `story` = an id such as `hachiko`; `classic` = the old fact Short.

## Shorts on the PC (spare, not in use)
Shorts run on GitHub, long videos on the PC (owner's choice, 23 Dec 2026). This repo is public, so its standard
GitHub runs are free and leave the private projects' minutes alone. If GitHub cannot run tonight's review (limit, outage),
the 23:00 task makes it on the PC, then also tries the daily Shorts there; Claude is asked only when the PC fails too (`src/backup.py`). If GitHub is ever down, `scripts/run_short.bat`
makes the missing Shorts on the PC; it asks YouTube which slots are filled first and again right before the upload.
It needs `GROQ_API_KEY` and `PIXABAY_API_KEY` in `.env` (`CF_ACCOUNT_ID` + `CF_API_TOKEN`: right-animal check).

## Free AI requests (shared by every video: Groq gives 100 writing requests a day)
* A true, complete chapter is written once. An unfinished long plan keeps its chapters in `data/long_chapters.json` for the next run.
* A writer whose daily limit is reached is skipped for 15 minutes, and a correction gets the draft it has to correct.
* A Short draft that doesn't fit its pictures is not fact-checked or scored. Test renders use no AI for titles and translations.
* GitHub: this repo is public, so its runs cost none of the monthly minutes that private repos share.

## Long videos: planned on GitHub, made on the PC (since 22 Dec 2026)
The PC has no API keys, so `long_plan.yml` does everything that needs one: it writes the script chapter by chapter,
picks and checks every clip, does the SEO and saves a plan in `data/long_plans/` (no keys in it). The PC only voices,
renders and uploads it (`scripts/run_long.bat` -> `run_long.py` -> `src/long_job.py`).
* Your own long scripts go first: put them in `studio/queue_long/` (`.txt` as in Studio, or `.json`).
* Each release has two evenings, three tries per evening, and a cut-off run carries on where it stopped. It runs at low
  priority, keeps the PC awake only while it works, and waits for the charger when the battery is under 50 %.
* Clean-up happens only after YouTube reports the video as processed, and removes only that video's clips, audio, shots,
  mp4 and thumbnail. Scripts, branding, settings, keys and your own Studio renders stay.
* Log: `logs/long.log`. Try it without uploading: `python -m src.pipeline --long --dry-run`.

## Funny animal Shorts (second daily Short, since Dec 2026)
* Real licensed clips of animals being naturally silly (goats, cats, dog zoomies, otters...) + an original comic
  voice-over in a rotating style (inner monologue, deadpan documentary, sports commentator, job review, roast,
  conspiracy). Never clips copied from other creators, never pranks or scared / hurt animals played for laughs.
* `content/funny.json`: 30 seeds with true quirks for the jokes, and 7 hand-written scripts used first (one a day),
  then `src/funny.py` has the LLM write new ones under the same rules.
* Mon / Wed / Fri the description and the channel's comment ask viewers for their pets' funniest moments.
* They go in the "Funny Animals 😂" playlist; the weekly review learns which comic styles work (`funny_weights`).
* Manual run: Actions -> daily Short -> `funny` = funny (only), `funny_seed` = an id such as `dog-zoomies`.

## Wild Pact Studio: any script -> finished video (free, since Dec 2026)
A free replacement for paid script-to-video tools (InVideo, Pictory, CapCut, Submagic). Every daily video uses
the same engine, and you can feed it your own scripts:
* **PC:** drag a `.txt` script onto `scripts\make_video.bat` (add `--long` for 16:9, `--upload` to publish).
* **GitHub (phone works):** add the script to `studio/inbox/`, then Actions -> *Wild Pact Studio* -> Run workflow
  with `script_file` = its path (or paste one line into `script_text`). Off by default = preview only: 12 stills
  + audio on the `previews` branch and the mp4 as a 1-day download. Tick `upload` to release it.
* Format: optional `title: / hook: / animal: / mood: / kind: / tags: / question:` lines, then one line per scene,
  with an optional `[footage phrase]` at the end. Examples in `studio/inbox/`. Full notes at the top of `src/studio.py`.

What it adds over the old renderer, modelled on the top editors:
* **Original music** (`src/soundtrack.py`): a new score composed for every video (emotional / playful / tense /
  epic, picked from the script), ducking under each word. No stock tracks, so no copyright claims.
* **Sound design:** a whoosh into every scene change, a cinematic hit under the hook title.
* **Captions:** a whole phrase (up to two lines) stays still in one place while the colour moves on with the voice; numbers
  and power words have their own. Words never change size, so nothing jumps.
* **A template of its own for every Short** (`src/look.py`): layout, colours, font, caption style, opening title, scene
  change, picture grade, sound effects, lead instrument and cutting pace. Whatever the last Shorts used rests, and no
  combination ever comes twice (the look is saved in `data/used_topics.json`). Long videos have wide templates of their
  own, with chapter titles and a thumbnail to match (`src/look_long.py`). Stories written by the AI also change
  the way they are told (`ANGLES` in `src/story.py`). The narrator, the WILD PACT mark and still captions stay.
* **Thumbnails for Shorts and long videos** (`src/thumb.py`): the best frame of the video's own clips, the animal cut out
  in front of a glowing background, with the script's 2-5 words very big. Colours and font change with every video. Only
  what the video really shows, so YouTube has no reason to call it misleading.
* **Camera motion:** a slow drift across every real clip, like a documentary camera move.
* `config/channel.json -> music` sets the levels or turns it off.

## The real moment, not just any animal of the kind (since 30 Dec 2026)
Stock clips show a calm animal of the same kind. Three free things come before them, in this order:
1. **Photographs of the real animal (`src/real.py`, `content/real_photos.json`):** `[photo reckless-carrying]` after a line. Public domain,
   CC0, CC BY or CC BY-SA only, picked by hand, credited in the description, and the screen says "Real photos". A photo of another
   animal in the same job is marked `other_animal`, and the description says so.
2. **Scenes of our own (`src/scenes.py`):** `[scene: what the picture shows]` after a line, for a moment nobody filmed. FLUX.2 klein 4B
   (Apache 2.0) draws it at Cloudflare in about 3 seconds, for about 104 of the 10,000 free units a day. A daily Short gets at most
   `scenes.perStory` (3), and only pictures in which the free AI viewer finds no mistake. The seed comes from the video, so no two
   videos share a scene. A refused picture is drawn once more. A story with no clips at all (Smoky's breed) may ask for a scene on every
   line: then up to 5 pictures tell it. Such a video gets YouTube's altered-content label, and the screen and the description say so.
3. **Real clips** for all other lines, and for any line whose photo or scene fails.

* **Why so few scenes:** YouTube does not pay channels for "a series showing repetitive scenarios of animals in exaggerated distress
  or peril", nor for mass-produced AI clips ([rules](https://support.google.com/youtube/answer/1311392)). Show the brave or kind moment, never an animal that
  suffers, and no recognisable faces of the people in the story.
* **Daily stories made from clips** can use a scene for a line no clip shows, never the first line and never two in a row.
* **Studio only:** `scenes: auto` / `scenes: all`, `character:`, and `motion: on` (FastWan 2.2 5B, Apache 2.0: the picture really moves for two
  seconds, 30 minutes a clip on a GitHub computer, so at most 180 minutes in 7 days).
* Without Cloudflare the same model draws on your own computer: `scripts/get_scene_model.sh` puts it in `SCENE_HOME`.

## Written for every age (since 22 Dec 2026)
YouTube Studio showed most viewers are 25-65+ and only about 5% are under 25, so scripts keep the scroll-stopping
hooks but drop slang: every line must land with a teenager and a grandparent (`GENZ` in `src/script.py`).

## The animal does what the voice says (`src/match.py`, since 22 Dec 2026)
Stock tags name the animal, not what it does, so "speedrun up the rock" once played over a goat's nose. Now:
* **Watch first.** A free vision model (Qwen 3.8 on Groq, the same model or Gemma 4 on Cloudflare while Groq is busy, Google Gemini as last backup)
  looks at numbered frames of each clip and notes every action with its seconds. Clips tagged with an action
  (climbing, running, scratching) are watched first. Results are kept in `data/clip_actions.json`, so a clip is
  watched once. Shots that claim movement get a second, closer look before they are used.
* **Funny Shorts are written from that list**: every line names its shot, and the shot starts at that second. A second
  pass scores each line against its picture; lines that don't match are rewritten or cut.
* **True stories and your own Studio scripts keep their words** (facts are never changed to fit a clip). Each line gets
  the moment that fits it best. If no free clip shows an action, a calm shot that doesn't contradict the line is used.
* **Wrong clips stay out.** Other species, lifeless animals, and lab or cage footage are left out (`match.suits`).
* **Not enough on film? Another animal.** A comedy needs 3 clips where something happens, a story
  needs 5 different clips of its animal (or breed). Otherwise the script waits in the queue and the next one goes out.
* **Long videos**: the planner on GitHub does the same per chapter and stores the seconds in the plan for the PC.
* The log prints `[match] score | line <- what the picture shows`. Without keys, quota or enough clips it falls back
  to searching by animal name, so a video is never lost.

## Nothing twice (since 25 Dec 2026)
* **A clip is shown in one video only**, for good (`data/seen_clips.json`, `footage.find_clips`). Too few new clips of an animal means
  another animal. The one exception: the remake of a faulty video may show that video's own clips again.
* **A story is told once**, Shorts and long videos together (`longform.told_stories`, `script.made_before`). Long videos use 6-7
  stories each, so `content/stories.json` needs new ones regularly; the planner stops rather than telling one again.
* **Authentic**: true stories come with facts from a source. The free writer's own ideas without a source are not used in long videos.

## Story Shorts are written from the clips (`src/seen.py`, since 25 Dec 2026)
* The daily story picks one of the animals in `content/animals.json` and watches its clips. The first time, it tells our own
  `script` for that animal: `shows` says which picture each line needs (`*`: any clear one), and a
  line no clip shows is left out (`goes_on`: lines that only make sense after the one before).
* When the animal comes back, the free writer makes a new story in which every line names its clip. Lines may only use what the clip shows and the facts listed there (each with
  its source page). A line that does not match its picture is rewritten, then cut; a wrong first line or an invented
  fact means another animal. An animal rests for 14 other stories.
* **The famous stories wait in `studio/waiting/`** (the crow mask, Tamworth's pigs, Capitan...): no free clip shows their
  moments. Move a file back to `studio/queue/` when its scenes can be shown, and it goes out next. Your own scripts in
  `studio/queue/` still go first. Without a queue there is no "next story" line on screen, so nothing is promised.
* Animals whose clips were watched on an earlier day go first, so a day without free AI left still gets matched pictures.
  If no story can be matched, one of our own stories goes out with clips searched by the animal's name.
* Back to the old way: `"storySource": "bank"` in `config/channel.json`.

## No breaks in the picture (`src/smooth.py`, since 22 Dec 2026)
Every clip is scanned once for frozen seconds, black moments and hidden cuts, and shots are placed between them, in
Shorts and long videos. A clip a little too short is slowed down instead of starting again, the same clip never plays
twice in a row when another fits, the camera drift moves in half-pixel steps, and every shot has an exact frame count
so cuts stay on the voice.

## The first second decides (since 24 Dec 2026)
YouTube says what counts is whether viewers choose to watch, how much they watch and how satisfied they are. Publish
time, tags and upload frequency do not decide long-term reach (YouTube Help 141805, 16089387, 16559651).
In Studio, 38 % stayed to watch our Shorts and 62 % swiped. The best (elephants, crows: 54 %) opened on a bright picture with
the animal in it from the first frame; the worst (goat, opossum, turtle: 17-19 %) opened dark, without the animal, or with a title over it.
* `framing.opening` cuts every candidate as the Short would open with it and scores the first 2.2 s (animal there from
  the first frame, big enough, bright). The best one goes first; the clip that fits the words wins when it is as good. Log: `[opening]`.
* **Test:** every other Short has no hook title over the first 2 seconds (`look.opening_title`). The weekly review
  compares who stayed and uses the winner once each side has 8 Shorts and they are 5 points apart.
* **The weekly review learns from "stayed"**, not only from views (`weekly.appeal`). It needs the YouTube Analytics API enabled in
  the Google project; until then it uses the Studio numbers saved in `data/retention.json`.
* **Every video is reviewed** (`src/review.py`), without Claude. Before the upload a free vision model looks at the finished
  Short (first picture, pictures against the words, subtitles); one that fails twice is not uploaded and the run takes another
  script. Every night `video_review.yml` checks all published videos (public, blocked, same script twice, stayed to watch,
  subscribers) and writes `reports/videos.md` in this order: the channel, the videos, the decisions for the next
  scripts (kinds of story that do well are picked more often, `review.leaning`). The best and weakest openings go into every new script. Few views are no
  reason for a remake; a real fault is.
* **The top channels are studied every night** (`src/rivals.py`), without Claude: the newest videos of ~30 big animal channels
  (`topChannels` in the config, plus the channels behind public hits). A video is compared with its own channel's usual one, trait by
  trait: length, title, theme, thumbnail. Clear differences that our videos lack are listed as our weaknesses in `reports/videos.md` and
  go into every new script and title (`rivals.brief`); animals that pull more are chosen more often (`rivals.favour`). Hand-written
  scripts stay as they are. Other channels' spoken words cannot be read, and nothing of theirs is copied.
* **Gemini is the backup AI** (`GEMINI_API_KEY`, free): it writes when Groq and Cloudflare have nothing left, and looks at clips last.
* **Scripts are written in batches** (`studio/queue/`, `source:` = where the facts were checked). The free AI writes a Short only when the queue is empty.
* **Where people leave** (`review.leaks`, every night): YouTube's retention curve of each Short. On 30 Dec 2026, of 100 people still
  watching at second 4, 48 were gone at second 12, which is where our scripts put date, place and names. While that stays above 33,
  every new script is told to keep the action going in lines 2 to 4 (`review.early_rule`). The queued scripts were changed the same way.
* **The review's decisions choose the kind of story** (`story.from_clips`): until 30 Dec 2026 every AI story was a "seen" one, whatever the numbers said.
* **One script, one video** (`script.made_before`): a script that already became a video is never rendered for upload again,
  not from the queue, the daily run or the Studio workflow. `data/used_topics.json` keeps a fingerprint of every narration.
  Only a video with a problem may be made again: `replace` (below), or `instead_of` in the Studio workflow, with its video id.
* **Replace a scheduled Short:** run the daily workflow with `replace` = its video id. The same script is
  made again for its slot and the old one stays on the channel as private; nothing is deleted.
* **Lessons from public hits** (`content/viral_lessons.json`): what 42 animal Shorts with 2 to 253 million views share. Every
  script prompt gets them. The weekly review lists fresh ones over a million views in `data/viral_hits.json` (3 searches,
  about 300 of the 10,000 free daily API units, no Claude). Titles are style only, never copied.
* **Wild Pact series** (`kind: pact`): animals that protect, teach or comfort each other, numbered on screen, own playlist.

## The animal stays in the picture (`src/framing.py`)
Every clip is scanned with a free detector (YOLOX-s, runs on the CPU, 36 MB downloaded once into `.cache/models`).
The 9:16 crop starts when the animal is there and follows it; an animal far too wide for the frame gets a wider
view over a blurred background; clips where the searched animal is hardly visible are dropped. If the free libraries have no usable
clip of an animal, that day's Short is about another animal: a wrong animal is never shown. The first shot is the clearest one found.
The log ends with `[framing] animal clearly in frame in N of M shots`. Without the detector, the sharpest area is used.

## Genius Pets & Trained Animals, search-led topics, reasons to come back
* `pet` and `trained` stories (Chaser, Magawa the hero rat, driving goldfish, why cats meow...) sit in
  `studio/waiting/` and in `content/stories.json`. Like `true` stories they may only use the listed facts.
* `src/demand.py` checks YouTube's search autocomplete: ideas people search for are picked more often, the writer gets
  the real searches, and the weekly review turns the questions people ask about pets into new stories.
* The series is numbered on screen ("Genius animals #3"), has its own playlist, and every story ends by naming the
  next one on screen and in the description (`teaser:` line in the script file).
* The weekly review ignores "rescued / abandoned animal" ideas: YouTube does not pay for that kind of video.

## YouTube SEO on every upload (since Dec 2026)

`src/seo.py` runs right before each upload (daily story Short, funny Short, long videos, Studio scripts):

- **Keyword research** from YouTube's own search autocomplete (free, no API quota): what people really type
  about this animal or story. Searches that don't match the video ("... movie", "... game") are dropped.
- **Title** with the main keyword in the first 40 characters, 20-70 characters, hook kept. Hand-written Studio
  titles stay word for word; if the keyword is missing it is added as ` | Hachiko True Story`.
- **Description**: keyword-rich first 150 characters (what search and "...more" show), the story, chapters that
  YouTube actually accepts (0:00 first, 3+, 10 s+ each), the series playlist link, a subscribe link, credits,
  3 hashtags last (#shorts on Shorts).
- **Tags**: exact searches first, then the writer's, the brand and broad tags, packed to the 500-character limit.
- **Global ranking**: keywords researched in 5 English markets (US, UK, India, Canada, Australia; phrases searched
  in many countries rank first), native titles + descriptions in the 17 biggest YouTube languages (Spanish,
  Portuguese, Hindi, Arabic, Indonesian, French, German, Russian, Japanese, Turkish, Vietnamese, Korean, Italian,
  Thai, Urdu, Bengali, Filipino), and each language's real local search phrase added as a tag. Same upload call,
  no extra quota. Change the lists in `seo.markets` / `seo.localize`.
- **Exact captions** from the narration timings on long videos (400 API units each; `seo.captions` = long | all | off).

Dry runs print and save the exact title, description and tags (`seo_preview` in the preview JSON).
If autocomplete or the free LLMs are down, the writer's metadata is used and the upload still happens.
Settings: `config/channel.json` -> `seo`.

## Pipeline
`src/script.py` picks a topic (weighted by what our viewers watch), a narrative format that differs from the last 3 videos,
then a free LLM (Groq -> OpenRouter free -> GitHub Models -> Pollinations) writes the script.
Guards reject banned words (educational/study, gore) and enforce hook length, word count and a seamless loop ending.
`src/footage.py` pulls real clips from Pexels / Pixabay (Wikimedia Commons fallback) and hand-picked cuts of
public-domain films (`content/free_films.json`), and never shows a clip in a second video.
`src/voice.py` voices each line with word timings: one deep, calm male narrator for every video (first of `voices` in
`config/channel.json`; the others are sound-alike backups, all lowered to the same depth by `voicePitch`).
Every line is trimmed, set to the same loudness and its long pauses shortened with soft joins; a video whose narration
still has a hole of 0.6 s is not uploaded. A voice that stops answering is replaced for the whole video, never for one line; `src/render.py` cuts a new shot
every ~2.5 s, keeps the clips' natural sound under the voice, adds word-by-word captions above the Shorts UI and masters
audio to -14 LUFS. `src/upload.py` refuses to upload to any channel except Wild Pact, then the mp4 and work files are deleted.

## Monetization guardrails
* Real footage only; `containsSyntheticMedia` is false. If an AI clip is ever added, set it to true in `config/channel.json`.
* No staged rescues, distress bait or gore (YouTube's July 2026 inauthentic-content update names "animal in distress then rescued").
* Every video differs in topic, format, story and footage; the weekly review keeps adding fresh true topics.

## Free-limit budget (shared with your other projects)
* GitHub Actions: Short ~7 min/day, review ~3 min/week. Long videos render on the PC (0 minutes). No artifacts or caches stored.
* YouTube Data API (same Google project as your other channels): uploads have their own limit of 100 a day; captions (400 each) and playlists (50) use the shared 10,000 units a day.
* Pixabay key is shared with your other channels: max 12 searches per run, 2 s apart, 24 h cache, stops on the first "too many requests". Edge voices free.

## Setup (once)
Double-click `SETUP_WILD_PACT.bat` in `D:\Projects\Animal Helping`, choose the Wild Pact channel in the Google window.
