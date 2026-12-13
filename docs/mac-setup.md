# Mac mini setup (M4, 16 GB RAM, external SSD)

This sets up the whole app on the Mac mini: database and queue in Docker, the API, the dashboard,
the background worker, and free local voices. Videos, cache and AI models live on the external SSD.
Docker and the database stay on the internal disk.

Allow about 45 minutes. Most of it is downloads.

## 1. Prepare the external SSD

1. Open **Disk Utility**, select the external SSD, choose **Erase**:
   - Name: `MediaSSD` (no spaces)
   - Format: **APFS**

   Erasing deletes everything on the drive. Copy anything you need off it first.
2. Create the app folder on it:
   ```bash
   mkdir -p /Volumes/MediaSSD/ai-media-factory/storage /Volumes/MediaSSD/ai-media-factory/models
   ```
3. **System Settings → Siri & Spotlight → Spotlight Privacy**: add `MediaSSD`, so macOS doesn't index video files.

## 2. Keep the Mac awake and recoverable

- **System Settings → Energy**: turn on **Prevent automatic sleeping when the display is off** and
  **Start up automatically after a power failure**.
- **System Settings → Users & Groups → Automatically log in as**: choose your user. macOS mounts external
  drives after login, so without this, jobs pause after a power cut until someone logs in.

## 3. Install tools and the app

Install [Homebrew](https://brew.sh) and [Docker Desktop for Mac (Apple silicon)](https://www.docker.com/products/docker-desktop/).
In Docker Desktop → Settings → Resources, set **Memory to 2 GB** and **CPUs to 2**. The database and queue
need little, and the rest of the memory stays free for voices and rendering.

```bash
git clone <your repo url> ~/ai-media-factory   # or copy the project folder
cd ~/ai-media-factory
git checkout feature/pipeline-v2-foundations-voice
make mac-setup
```

`make mac-setup` installs Python 3.12, Node, FFmpeg and espeak-ng, creates `.venv`, installs the backend
and frontend dependencies, and creates `.env`.

## 4. Configure `.env`

Open `.env` and set at least:

```bash
AUTH_SECRET=<a long random string: run `openssl rand -hex 32`>
ENCRYPTION_KEY=<another long random string; keep it safe>

STORAGE_ROOT=/Volumes/MediaSSD/ai-media-factory/storage
STORAGE_VOLUME=/Volumes/MediaSSD
MODELS_DIR=/Volumes/MediaSSD/ai-media-factory/models

GEMINI_API_KEY=<your free-tier key from https://aistudio.google.com/apikey>
```

Optional, recommended: the free Azure Speech tier (**F0**) for the most expressive voices.

1. In the Azure portal, create a **Speech** resource with pricing tier **Free F0**.
2. Copy its key and region into `.env`:
   ```bash
   AZURE_SPEECH_KEY=<key>
   AZURE_SPEECH_REGION=<region, e.g. centralindia>
   ```

If you already used the app on the Linux machine, copy `.env` from there and change only the storage lines.

## 5. Local voices and word timings (free)

```bash
make local-ai    # Kokoro voices + mlx-whisper (word timings), ~1 GB of Python packages
make models      # Kokoro voice model, ~120 MB, saved to MODELS_DIR
make storage-check
```

`make storage-check` should print `'ok': True` with the free space on the SSD.

The first render with Whisper downloads the `small` model (~500 MB) into `MODELS_DIR` on the SSD.

## 6. Start everything

```bash
docker compose up -d
cd backend && ../.venv/bin/alembic upgrade head
# first install only: create the administrator (it asks for a password)
../.venv/bin/python -m app.cli create-admin --email you@example.com --name "Your Name" --phone +910000000000
cd ..
```

Then in three terminal tabs:

```bash
make backend
make frontend
make worker      # scheduled jobs + background renders; WORKER_CONCURRENCY=2 by default
```

Open http://localhost:3000 and sign in.

## 7. Turn on the enhanced pipeline

In the dashboard, open **Settings**:

- **Production pipeline → Enhanced (beta)**
- **Narrator**:
  - **Auto** picks Azure when its key is set, otherwise Kokoro, otherwise Piper or espeak-ng.
  - **Kokoro** forces the free local voices.

To compare, keep **Classic** selected on a copy of a script and render both.

Choosing **Edge neural voices** uses Microsoft's free Edge read-aloud service without an account. It is
unofficial and can change without notice. Prefer Azure F0 for anything you rely on.

## 8. Music and sound effects (one-time)

Download royalty-free tracks and sound effects, then drop them into mood folders on the SSD:

```
/Volumes/MediaSSD/ai-media-factory/storage/music/upbeat/      playful/   calm/   mysterious/   epic/   sad/
/Volumes/MediaSSD/ai-media-factory/storage/sfx/whoosh/        thud/  pop/  ding/  laugh/  step/  suspense/  success/
```

Good free sources:

- YouTube Studio → **Audio Library** (safe for YouTube)
- Pixabay Music and Sound Effects
- Freesound, filtered to **CC0** licences

Get 3–5 tracks per mood and a few variants per sound effect. The enhanced pipeline picks music from the
script's mood and keeps the same choice when you re-render. Anything missing falls back to
`music/bed.mp3` and the built-in effects.

## Day-to-day

- If the SSD is unplugged, renders stop with "Render paused: the storage drive … is not mounted". Reconnect it and render again.
- The worker cleans up nightly at 03:30. It deletes cache entries unused for 21 days and leftover temporary
  folders. Finished videos, thumbnails and captions are never deleted. Run `make cleanup` to clean up now.
- Memory: with Docker at 2 GB, Kokoro, Whisper `small` and two renders at once fit comfortably in 16 GB.
  If the Mac starts swapping (Activity Monitor → Memory Pressure is yellow), set `WORKER_CONCURRENCY=1`.
