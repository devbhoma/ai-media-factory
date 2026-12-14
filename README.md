# AI Media Factory

A local YouTube desk for one curiosity channel in English or Hindi. It researches topics, drafts Shorts, renders illustrated videos, and uploads only after you approve them.

The first channel profile is general-audience curiosity entertainment: What If scenarios, strange facts, and short original funny situations. The database is shaped for more channels later. The screen operates one channel.

## What runs where

- Postgres and Redis run in Docker.
- FastAPI, the Next.js dashboard, Celery, FFmpeg, and local speech run on the machine.
- Paid calls can include the writing model, the image provider, and Azure Speech when selected.
- Scene-by-scene generative video APIs are not part of this version.

## Daily operating model

Turn on **Channel → Autopilot** and the desk runs the whole loop once a day: topics (from your series, or trend research), story ideas, scripts, a fact check, renders, and release. The **Inbox** (home page) lists only what needs you: videos to approve and schedule, scripts it could not approve, failures and alerts.

**Auto-publish** is a toggle:
- **Off (default):** finished videos wait for one-tap **Approve & schedule**, which uses the next free publish slot.
- **On:** videos that pass quality and fact checks are scheduled automatically.

Per-run limits and a monthly budget keep spend predictable. See [docs/autopilot.md](docs/autopilot.md).

## Setup

That runs the following, from the backend directory:

```bash
cd backend && ../.venv/bin/uvicorn app.main:app --reload --port 8000
cd backend && ../.venv/bin/alembic upgrade head
source .venv/bin/activate

```

```bash
cp .env.example .env
# Set AUTH_SECRET and ENCRYPTION_KEY before anyone else can open the dashboard.

docker compose up -d
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
cd backend
../.venv/bin/alembic upgrade head
../.venv/bin/uvicorn app.main:app --reload --port 8000
```

In another terminal:

```bash
cd frontend
npm install
npm run dev
```

Background workers and the daily schedule (research 06:00, autopilot at its run hour, analytics 20:00 IST):

```bash
make workers
```

With `RUN_JOBS_INLINE=true`, the dashboard buttons run work in the API process, so you can use the desk before starting Celery. The API then also runs the daily schedule itself (analytics 20:00, autopilot, morning research for autopilot channels, cleanup and the stuck-work sweeper); set `INLINE_SCHEDULER=false` to turn that off. Admins can see each job's last run at `GET /api/admin/schedule`.

Analytics needs two Google APIs enabled in the Google Cloud project of your YouTube sign-in: **YouTube Data API v3** (live views, likes, comments) and **YouTube Analytics API** (time viewed, retention; these arrive about two days late). If the second is off, the Inbox shows an alert. For daily use set `RUN_JOBS_INLINE=false` and run `make workers` (default queue, a one-at-a-time media queue for renders and uploads, and the beat scheduler). A restart then no longer kills a running render, and a sweeper recovers anything that stops.

Create the administrator once, from `backend/` (it asks for a password):

```bash
../.venv/bin/python -m app.cli create-admin --email you@example.com --name "Your Name" --phone +910000000000
```

Open http://localhost:3000 and sign in with that email or phone number. Sign-up is invite-only: the administrator invites people from the **Account** page, and each person gets a separate workspace and enters their own AI keys.

Text generation uses `OPENAI_API_KEY` when it is set. If that key is empty and `GEMINI_API_KEY` is set, topic angles and scripts use Gemini instead. Scene art uses Gemini's image model when that plan allows images. If the image quota is closed, scenes are still illustrated rather than drawn as text cards.

## Series, stories and the cast

- **Channel → Series & cast.** A series is a recurring show (premise, lesson, search phrases) with a fixed cast.
  *Suggest series* proposes original shows with characters; *New topics* writes episode ideas inside a series, using
  what people search on YouTube. While any series is active, autopilot takes its topics from series instead of trend
  research (`topic_source` in Autopilot settings).
- **Cast = character bible.** Look, colours and voice are fixed: scripts can't change them and every render draws them
  the same. *Draw reference picture* makes a picture of each character; image providers that accept references
  (Gemini with image quota, OpenAI) use it to keep painted scenes consistent.
- **Writing.** Stories use a stronger model (`GEMINI_STORY_MODEL`, default `gemini-3.5-flash`, falling back to
  `GEMINI_MODEL` when busy) and know the series, the cast and what the animation can draw. A second, cheaper call
  checks each story against a checklist (hook, places, lesson, kid safety, drawable, cast, originality); that score
  ranks stories. Scripts are written in two steps: the words first, then the scene data from exactly those words
  (`SCRIPT_TWO_STEP=false` returns to one step). Words in the wrong script (Latin letters in Hindi) are repaired, or the
  draft is refused.
- **Safety.** Other people's characters, franchises, games and brands (English and Hindi) are blocked in topics,
  stories, cast and video checks; add your own in Settings. Made-for-kids channels also block unsuitable themes.

## Formats, storyboard and episodes

- **Storybook** format: each place is painted once by the image provider (no characters in it) and the cast is drawn on
  top, so characters look identical in every video. Needs an image provider (Illustrated is free; it works without a
  key but is slow and can't use reference pictures). Picture formats never fall back to text cards.
- Every scene is cut into 2–3 second shots (wide, medium, close-up, reaction) following who speaks (`shot_pacing`,
  `shot_seconds` in the render settings).
- **Storyboard** on the script page shows every shot with its lines in seconds, before the full render, and lists
  anything that can't be drawn. Storybook places painted for the storyboard are reused by the render.
- **Episodes** shows the whole pipeline on one board; each card opens one episode with Idea, Story, Script and Video
  tabs. The older list pages stay available from each column's *Full list*.

## Roadmap v2 tools

See [docs/roadmap-v2.md](docs/roadmap-v2.md).

- **Sprite sets.** Channel → Series & cast → *Make sprite set* paints 14 poses of a cast member from the reference
  picture (needs Gemini image billing or an OpenAI key). Videos then draw that character from the painted poses.
- **Picture check.** With a Gemini key, one frame per scene is checked against the script; results are on the
  episode's Video tab. Storybook places that fail are repainted once.
- **Variety.** Stories and series topics that mean the same as earlier ones (also across Hindi and English) are
  skipped; recent story shapes are avoided.
- **Long video.** *Long video* on a series card makes a 16:9 compilation of its finished Shorts, with chapters.
- **Hero shots** (paid, off): `HERO_SHOTS=1` animates an early wordless scene with Gemini Omni.
- **Maintenance.** `make backup` (also nightly), `make cleanup-report` (dry run; nothing is deleted without the
  printed confirmation code), `make eval-render` / `python -m app.cli eval-compare` (test-set contact sheets and
  ratings), `make audio-check` (music/sound licences; unlicensed audio holds auto-publish).
- **Where viewers leave.** After each analytics collection, Insights shows the second where most viewers swipe
  away (from YouTube's retention curves). The script writer keeps the first scene shorter than that.
- **Music.** `make music` writes original background tracks (3 per mood) into `storage/music/<mood>/` and records
  them as made by the app, so they need no outside licence. Add your own tracks next to them and record their
  licence with `python -m app.cli audio-check --write-template`.

## Narration and preview

In **Topics**, select **Generate topics** to run research on demand, or **Add topic** to enter your own idea. Accept a topic, then select **Draft script** in **Scripts** to queue it. Draft progress and retry actions are saved in the dashboard so you can return later.

Choose the script language and narrator in **Settings**. Hindi draft generation uses the configured writing model. In **Scripts**, edit each beat's spoken line, planned length, and overlay before approval. Rendering measures the recorded line for each beat, then builds the picture and downloadable subtitles on the same timeline.

For Azure Speech, set `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION` in `.env`, restart the API and any worker, and choose **Azure Speech** in Settings. Set `AZURE_SPEECH_EN_VOICE` or `AZURE_SPEECH_HI_VOICE` to change the narrator. `AZURE_SPEECH_COST_PER_MILLION_CHARS` enables estimated cost tracking using your regional rate.

## Enhanced pipeline (beta)

Switch **Settings → Production pipeline** to **Enhanced** to turn on:

- per-character voices for dialogue;
- emotion-aware delivery (speaking styles, pace and pitch per line);
- automatic speed-up when a Short runs past 60 seconds;
- word-timed captions;
- a mood-based music and sound-effects library;
- a render cache, so unchanged voice lines, pictures and scenes are reused on re-render.

The **Classic** pipeline is unchanged and stays the default.

Free local voices: `make local-ai && make models` (Kokoro). For running on a Mac mini with an external SSD,
see [docs/mac-setup.md](docs/mac-setup.md).

## Machine tools

- FFmpeg and ffprobe on `PATH`, or `FFMPEG_BIN` / `FFPROBE_BIN`.
- Local speech: `espeak-ng`, or Piper via `PIPER_BIN` and `PIPER_MODEL`.
- Optional royalty-free music file at `storage/music/bed.mp3` or `MUSIC_BED_PATH`. The renderer still finishes without it.
- macOS: `brew install ffmpeg espeak-ng`.

## YouTube

- `YOUTUBE_API_KEY` is used for public search. `search.list` costs 100 quota units, so the collector caps keywords and results.
- Upload and analytics use OAuth. Create a desktop/web client and set `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, and `YOUTUBE_REDIRECT_URI` (`http://localhost:8000/api/youtube/oauth/callback` for local use).
- Connect the account from Settings. Uploads use a resumable request and will not upload the same episode twice.

## Tests

```bash
cd backend && ../.venv/bin/pytest
```
