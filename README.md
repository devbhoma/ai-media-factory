# AI Media Factory

A YouTube studio that runs on your own Mac. You create **shows** with a fixed cast; the app finds ideas, writes
stories and scripts, records voices, draws the videos, checks them, and uploads them to YouTube after you approve them.
It works in Hindi and English, for Shorts and long videos.

Pictures, text and voices can all be made without paid services. Cloud models (Gemini, OpenAI, Azure Speech) are optional.

**Contents:** [Requirements](#requirements) · [Setup](#setup) · [Free local AI](#free-local-ai) ·
[YouTube](#connect-youtube) · [First video](#first-video) · [Daily use](#daily-use) · [Settings](#settings-in-env) ·
[Commands](#commands) · [Tests](#tests) · [Problems](#problems-and-fixes) · [Project layout](#project-layout) ·
[More documents](#more-documents)

## How it fits together

| Part | What it does | Where it runs |
|---|---|---|
| Portal (Next.js) | the screens you use | http://localhost:3000 |
| API (FastAPI) | all the work; in development also the daily jobs | http://localhost:8000 |
| Postgres 16 | shows, scripts, videos, schedule | Docker, port **5533** |
| Redis 7 | live updates and the job queue | Docker, port 6379 |
| Workers (Celery) | renders and daily jobs, for production use | on the Mac, optional |
| Ollama | local text model | on the Mac, port 11434, optional |
| `storage/` | videos, pictures, audio, backups | on disk, not in git |

## Requirements

### Computer

| | Minimum | Recommended |
|---|---|---|
| Machine | any Mac or Linux PC, with cloud models | Mac with Apple chip (M1 or newer) |
| Memory | 8 GB | 16 GB (needed for local pictures and text) |
| Free disk | 10 GB | 50 GB with the local models and room for videos |

Local pictures need an Apple chip. The app is developed and tested on a Mac mini M4 with 16 GB.

### Programs

| Program | Version | Needed for |
|---|---|---|
| Python | 3.12 | API and workers |
| Node.js | 20 or newer | portal |
| Docker (Docker Desktop or Colima) with Compose | current | Postgres and Redis |
| FFmpeg and ffprobe | 7 or newer | every video |
| Google Chrome | current | ब्लॉक वर्ल्ड and jungle band videos (used hidden) |
| espeak-ng | any | optional, simplest offline voice |
| Homebrew | current | only for `make mac-setup` |

Hindi captions use a font that comes with macOS. On Linux install Noto Sans Devanagari.

### Accounts and keys

| Account | Needed? | Used for |
|---|---|---|
| Google Cloud project with a sign-in client | to publish | YouTube upload, statistics, Google Drive backup |
| YouTube API key | optional | trend search |
| Gemini API key | optional | cloud text and pictures, automatic picture check |
| OpenAI API key | optional | cloud text and pictures |
| Azure Speech key | optional | official neural voices |

## Setup

To move an existing studio with its shows and videos, or to invite people, see
[docs/new-system-setup.md](docs/new-system-setup.md). For a first install, go on here.

Allow time for the downloads. All commands start in the project folder.

### 1. Get the code

```bash
git clone <repository url> ai-media-factory
cd ai-media-factory
```

### 2. Install

On a Mac with [Homebrew](https://brew.sh), install and start Docker, then:

```bash
make mac-setup
```

This installs Python 3.12, Node, FFmpeg and espeak-ng, creates `.venv`, installs all packages, and creates `.env`.

By hand (Linux, or without Homebrew), once the programs above are installed:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
(cd frontend && npm install)
cp .env.example .env
```

### 3. Fill in `.env`

```bash
AUTH_SECRET=<output of: openssl rand -hex 32>
ENCRYPTION_KEY=<another output of: openssl rand -hex 32>
RUN_JOBS_INLINE=true
```

- Keep `ENCRYPTION_KEY` safe and never change it later: it locks the stored YouTube sign-in and API keys.
- `RUN_JOBS_INLINE=true` lets the API do everything itself, the simplest way to start. See [Daily use](#daily-use).
- `DATABASE_URL` must use port **5533**, as in `.env.example`.
- `.env` holds secrets. It is ignored by git; never commit or share it.

### 4. Start the database and create the tables

```bash
make up
(cd backend && ../.venv/bin/alembic upgrade head)
```

### 5. Create your administrator account (once)

```bash
(cd backend && ../.venv/bin/python -m app.cli create-admin --email you@example.com --name "Your Name" --phone +910000000000)
```

It asks for a password.

### 6. Start the app

In two terminals:

```bash
make backend     # API on port 8000
```

```bash
make frontend    # portal on port 3000
```

Open http://localhost:3000 and sign in. To check the API, open http://localhost:8000/api/health: `database` and
`redis` should be `true`.

Sign-up is by invitation: the administrator invites people on the **Account** page, and each person gets a separate
workspace.

## Free local AI

Each part is optional and can be added later. Together they need about 16 GB on disk, and more while downloading.

### Voices

```bash
make local-ai    # Kokoro voices and Whisper word timings
make models      # Kokoro voice model, about 120 MB
```

The **Hindi neural narrator** uses Microsoft's free online Edge voices, without an account. That service is unofficial
and sometimes drops a line; the app then uses an offline voice and shows a warning on the video.

### Text (stories and scripts)

```bash
make local-text                      # installs Ollama inside tools/vendor
make ollama                          # keep this running in its own terminal
make local-text MODEL=gemma4:12b     # in another terminal: downloads the model, 7.7 GB
```

### Pictures (Mac with Apple chip)

FLUX.2 Klein 4B runs through mflux in its own Python environment:

```bash
python3.12 -m venv tools/vendor/mflux-venv
tools/vendor/mflux-venv/bin/pip install mflux==0.24.0
tools/vendor/mflux-venv/bin/mflux-save --model flux2-klein-4b --quantize 4 --path tools/vendor/models/flux2-klein-4b-q4
```

The last command downloads the full model (about 16 GB) and saves a small 4.3 GB copy, which the app uses. Making a
picture needs about 6 GB of free memory, so close large apps before drawing picture videos.

### Switch it on in the portal

In **Settings**:

- **Image provider:** *This Mac only (free)*
- **AI models:** choose the local model for each task, then press *Test the local model*
- **Narrator:** *Hindi neural narrator*, or *Kokoro (local, free)*
- **Production pipeline:** *Enhanced*, for character voices, word captions, music and faster repeat renders

Scripts written by the local model always wait for you to read them.

## Connect YouTube

1. In [Google Cloud Console](https://console.cloud.google.com), create a project and enable **YouTube Data API v3**
   and **YouTube Analytics API**. Also enable **Google Drive API** if you want video backups.
2. Set up the OAuth consent screen and add your Google account as a test user.
3. Create an OAuth client of type **Web application** with this redirect address:
   `http://localhost:8000/api/youtube/oauth/callback`
4. Put the values in `.env` and restart the API:
   ```bash
   YOUTUBE_CLIENT_ID=
   YOUTUBE_CLIENT_SECRET=
   YOUTUBE_REDIRECT_URI=http://localhost:8000/api/youtube/oauth/callback
   YOUTUBE_API_KEY=          # optional, for trend search
   ```
5. In the portal, open **Settings** and press **Connect YouTube**.

Good to know:

- While the Google app is in "Testing", the sign-in ends after 7 days and must be renewed in Settings.
- Google may keep uploads from unverified projects private until the project passes its API audit.
- YouTube also limits uploads per account and day. Refused uploads are tried again automatically.
- Each workspace publishes to one YouTube channel.

## Connect Facebook and Instagram (optional)

One Meta app covers both. The steps are in [docs/facebook-instagram.md](docs/facebook-instagram.md); then press
**Connect Facebook and Instagram** in **Settings**, and post a finished video from its own page.

## First video

1. **Shows:** create a show and its cast. Looks and voices stay the same in every episode.
2. Add ideas to the show, or let the app suggest them.
3. Open an idea and go through story and script. Read the script and approve it.
4. Render. The finished video is checked for length, sound and picture faults.
5. **Inbox:** watch the video, then press **Approve & schedule**.

The automatic checks do not catch every wrong picture, so watch each video before you publish it.

## Daily use

The menu has five areas: **Home**, **Shows**, **Inbox** (everything that needs you), **Publishing** (calendar and
statistics) and **Settings** (including Autopilot).

The administrator also has the **Control room**: the schedules of all shows, how far each video is, everything that
runs in the background (pause, stop, retry, order) and the health of the system. On a phone, open it from Home.
Under **Schedule** a show can make its own Shorts: switch on "Make the videos by itself". It then starts each video 3 days
before its publish time, waits for you to read the script, makes the video, and waits again for you to book it.
Switch off "I check the script" and "I check the video" and the show is fully automatic: the app checks each script itself
and sends the finished video to YouTube about 12 hours before its time. Until then you can stop it under **Production**.

**Autopilot** can run the chain once a day: ideas, stories, scripts, rendering, and publishing if you allow it. It is
off until you turn it on. Details: [docs/autopilot.md](docs/autopilot.md).

### Two ways to run it

| | Simple | With a separate worker (recommended) |
|---|---|---|
| Start | `make backend`, `make frontend` | the same, plus `make worker` |
| If the API restarts | the running video starts its current step again | it goes on undisturbed |

Both need `RUN_JOBS_INLINE=true` in `.env`. Nothing is lost when you stop either of them: unfinished work goes on the
next time. After an update of the app, press **Restart** on the worker in the Control room. The older setup with Celery
and Redis (`RUN_JOBS_INLINE=false`, `make workers`) still works, but its work cannot be controlled from the Control room.

With local text, `make ollama` must also be running.

### Automatic jobs (India time)

| Time | Job |
|---|---|
| 02:50 | database backup into `storage/backups` |
| 03:10 – 03:45 | Drive backup, clean-up |
| 06:00 | trend research |
| your run hour | Autopilot, if it is on |
| 20:00 | statistics |

**The Mac must be awake.** Nothing is made or uploaded while it sleeps. Videos already scheduled on YouTube still go
out. While a video, script or upload is being made, the app keeps the Mac awake by itself. To keep it awake always:

```bash
caffeinate -i make backend
```

### Start by itself (macOS)

`make autostart` starts the AI, the backend and the portal at every login, starts each again when it stops, and keeps the
Mac awake. A copy that already runs in a terminal is left alone and replaced only after it ends. `make autostart-off`
takes it away. Logs are in `~/Library/Logs/ai-media-factory`. To stop the backend for good, switch autostart off first.

It needs a login: after a restart, an update or a power cut a Mac with FileVault waits for your password, and until then
nothing is made. The database must start by itself too (Colima or Docker Desktop at login).

## Settings in `.env`

[.env.example](.env.example) lists the usual settings with explanations; all of them, with defaults, are in
[backend/app/core/config.py](backend/app/core/config.py). The most used:

| Name | Meaning |
|---|---|
| `DATABASE_URL`, `REDIS_URL` | connections; the defaults fit `docker-compose.yml` |
| `AUTH_SECRET`, `ENCRYPTION_KEY` | sign-in and encryption secrets |
| `RUN_JOBS_INLINE` | `true` (normal), `false` for the older Celery setup |
| `STORAGE_ROOT` | where videos are kept (empty: `storage/`) |
| `STORAGE_VOLUME` | name of an external drive that must be connected |
| `MODELS_DIR` | voice and Whisper models (empty: `storage/models`) |
| `GEMINI_API_KEY`, `OPENAI_API_KEY` | optional cloud models |
| `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` | optional Azure voices |
| `LOCAL_LLM_MODEL` | local text model (default `gemma4:12b`) |
| `FFMPEG_BIN`, `FFPROBE_BIN` | only when FFmpeg is not on the `PATH` |

Restart the API and any workers after a change.

## Commands

| Command | What it does |
|---|---|
| `make up` | start Postgres and Redis |
| `make backend` / `make frontend` | start the API / the portal |
| `make worker` | do the background work in its own processes |
| `make workers` | the older Celery workers (`RUN_JOBS_INLINE=false`) |
| `make ollama` | start the local text model |
| `make test` | run the tests |
| `make backup` | back up the database now |
| `make cleanup` | delete old temporary files and unused cache |
| `make storage-check` | show whether storage is ready and the free space |
| `make music` | make original background music |
| `make audio-check` | list music and sounds without a recorded licence |

Special videos, from the `backend/` folder:

```bash
../.venv/bin/python -m app.cli block-story <name>      # long block-world story
../.venv/bin/python -m app.cli jungle-song <name>      # jungle band song
../.venv/bin/python -m app.cli jungle-concert <name>   # long jungle band concert
```

These need their shows in the portal first. The names are the files in `block_world/stories`, `jungle_band/songs` and
`jungle_band/concerts` under `backend/app/modules/video_rendering/`.

### Update to a new version

```bash
make backup
git pull
.venv/bin/pip install -r backend/requirements.txt
(cd frontend && npm install)
(cd backend && ../.venv/bin/alembic upgrade head)
```

Then restart the API, the portal and any workers.

## Tests

```bash
make test
```

The tests use their own temporary database and do not touch your data.

## Problems and fixes

| Problem | Fix |
|---|---|
| API cannot reach the database | run `make up`; check that `DATABASE_URL` uses port 5533 |
| "relation does not exist" | run `alembic upgrade head` (setup step 4) |
| Renders never start | look in the Control room: is everything paused, or the heavy worker stopped? |
| Local text model is not found | start `make ollama`; check that the model was downloaded |
| Picture videos are very slow or fail | close other apps; about 6 GB of memory must be free |
| "Block-world videos need Google Chrome" | install Google Chrome |
| YouTube sign-in expired | **Settings → Reconnect YouTube** |
| "Render paused: the storage drive … is not mounted" | connect the external drive and render again |
| Portal breaks after `npm run build` | do not build while `make frontend` runs; restart it |

## Project layout

```
backend/app/api        web addresses of the API
backend/app/modules    the work: stories, scripts, voices, pictures, video, publishing, autopilot
backend/app/workers    background jobs and the daily schedule
backend/alembic        database changes
backend/tests          tests
frontend/src           the portal
docs                   plans and guides
storage                videos, audio, backups (not in git)
tools/vendor           local programs and models (not in git)
```

## More documents

- [**Set up on another computer:** move the studio, new accounts, onboarding](docs/new-system-setup.md)
- [Mac mini with an external drive](docs/mac-setup.md)
- [Autopilot](docs/autopilot.md)
- [Local AI: choices and test results](docs/local-ai-plan.md)
- [Shows in the portal](docs/ux-shows-plan.md)
- [Video templates](docs/video-templates-plan.md)
- [Block-world show](docs/block-world-plan.md) and [jungle band show](docs/jungle-band-plan.md)
- [January 2027 plan](docs/january-2027-plan.md)
