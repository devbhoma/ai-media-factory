# Roadmap v2: pictures, variety and measurement (Dec 2026)

Branch: `feature/content-quality`. Follows [quality-plan.md](quality-plan.md) (phases 1–6, done 13 Dec).
Every step: analyse → implement → test → validate → record status at the bottom. A box is ticked only after its
test or check has passed. Nothing is deleted from the database or storage without the owner's approval.

## Why this order

The review of `discussion/ImprovementsFutureRoadmap.md` against the code found one dominant cause and three
supporting ones:

1. **The picture engine is the ceiling.** Every character, vehicle and background is drawn frame by frame from
   PIL shapes (`engines/puppet_2d.py`, `entities_2d.py`; the "3D" engine is depth-sorted PIL polygons). A fixed
   vocabulary of drawable things means repetition, a slideshow feel and "undrawn" items, and since Phase 4.1 the
   story writer is told what can be drawn, so the renderer also narrows the stories.
2. **The best path built is not running.** Storybook needs an image provider; the Gemini key has no image quota,
   so it falls back to Pollinations (slow, no reference pictures, unclear commercial terms).
3. **Quality is not measured.** No retention data (YouTube Analytics API off), 11 videos, no baseline; rendered
   clips are checked for duration, blank frames and motion, never for whether the picture matches the script.
4. **Duplicate detection is lexical.** Word overlap and character trigrams miss paraphrases ("monkey finds
   treasure" vs "ape discovers gold") and never compare story shapes.

Deliberately not in this plan (decided in the review): ten visual styles, real 3D, fully local generation on a
16 GB M4, Remotion/n8n, fifteen categories on one channel, a full UI rebuild.

## Step 0: Unblock and measure
- [x] 0.1 `.db_backup/` ignored by git (it holds OAuth tokens and workspace secrets).
- [x] 0.2 Scheduled database backup: nightly `pg_dump` into `<storage>/backups`, newest 14 kept; skipped on SQLite;
      `make backup` for a manual one.
- [x] 0.3 Cleanup dry run: `python -m app.cli cleanup-report` lists every unpublished topic, story, script,
      episode and file that a fresh start would remove, and everything it keeps (published episodes with their
      script, story, topic, assets, analytics; channels, series, cast, accounts, settings). Writes a JSON report.
      `--apply` exists but refuses without the report's confirmation code, so nothing is deleted by accident.
- [x] 0.4 Test set: `python -m app.cli eval-render` renders a fixed set of scripts (or given episode ids), writes a
      contact sheet per video (one frame per shot) and a `ratings.json` for 1–5 human scores, into
      `<storage>/eval/<date>/`. Same input every time, so before/after is comparable.
- [x] 0.5 Hardware encoding on the Mac: `VIDEO_ENCODER=auto` uses `h264_videotoolbox` when FFmpeg has it,
      otherwise `libx264`.
- Needs the owner: enable **YouTube Analytics API** in Google Cloud; turn on **Gemini image billing** (or set an
  OpenAI key); install FFmpeg on this machine (`brew install ffmpeg`).

## Step 1: Painted cutout characters and picture checks
- [x] 1.1 Sprite set per cast member: ~14 variants (idle in five expressions, two talking mouths, walk, run, sit,
      wave, point, jump, think) generated once from the reference picture, on a plain background, cut out locally
      (border flood-fill keying; `rembg` used when installed), cropped, stored, listed on the character.
      Refused with a clear message when the provider can't take reference pictures (consistency would break).
- [x] 1.2 Cutout drawing in the 2D engine: a cast member with a sprite set is drawn from it instead of PIL shapes:
      best (pose, expression) match, flipped for facing, mouth-open variant while the voice is loud, breathing,
      walk/run bounce, jump arc, ground shadow, same shot plan and camera. Everyone else keeps the puppet.
- [x] 1.3 Picture check per scene (vision model): one frame per scene is shown to Gemini with the scene's
      expected characters and place; it reports who is visible, stray text, and a 0–100 match. Below the threshold,
      a painted place is repainted with a new seed (bounded attempts), and the result is stored on the scene
      report. Off without a Gemini key; never blocks a render on its own outage.
- [x] 1.4 Writer freedom: when the channel's format paints its places (storybook), the story/script writer is no
      longer limited to the drawable list for places and scenery.
- [x] 1.5 UI (written; not type-checked here: no Node.js on this machine): "Make sprite set" on each cast member, with the variants shown; picture-check results on the
      episode's video tab.

## Step 2: Story variety
- [x] 2.1 Meaning-based duplicates: multilingual embeddings (Gemini `gemini-embedding-001`) stored on topics and
      stories; similarity = max(lexical, embedding), so paraphrases are caught. Cosine in Python (hundreds of
      rows); pgvector only when it is needed.
- [x] 2.2 Story shapes: the checklist review also labels conflict, resolution, setting and twist; the writer is
      told the shapes used in the last N stories of the series and asked for a different one; a story repeating
      the last shape twice is ranked down.
- [x] 2.3 Episode memory: the writer sees short summaries of the series' previous episodes (continuity, no
      repeats).

## Step 3: Audio provenance
- [x] 3.1 Licence registry: `licenses.json` next to the music and sound folders (file → source, licence, url).
      Every track used is recorded on the episode with its licence; a track without an entry is reported in QC and
      blocks auto-publish (manual approval still possible).
- [x] 3.2 `make audio-check`: counts per mood/cue folder and lists files without a licence entry.

## Step 4: Hero shots (optional, paid)
- [x] 4.1 Image-to-video with a per-video budget cap: Gemini Omni (`gemini-omni-1.2-flash`, Interactions API; the
      Veo 3.1 previews were shut down in the Gemini API on 22 Oct 2026). Off by default (`HERO_SHOTS=0`). An early
      scene where nobody speaks is drawn as usual, its first frame is animated, the clip replaces the scene (own
      audio removed); any failure keeps the drawn scene.

## Step 5: Long-form
- [x] 5.1 Compilations: a 16:9 video made from finished Shorts of one series (each centred on a blurred,
      widened copy of itself, with a short title card), stored as its own long-form episode for approval.
- Later: original 3–5 minute episodes once Step 1 is proven on Shorts.

## Step 6: Reach
- [x] 6.1 Localised titles and descriptions (Hindi ⇄ English) sent with each upload (`localizations`), so search
      in the other language finds the video. Note: the YouTube Data API cannot upload extra audio tracks, so a
      second-language audio track stays a manual step in YouTube Studio.

## Acceptance criteria
- Test set: average human rating ≥ 4/5 for storybook + sprite renders (baseline recorded first).
- Picture check: ≥ 95% of scenes pass on the test set.
- Duplicates: a paraphrased story of an existing one is flagged (test with recorded embeddings).
- Zero franchise matches in titles, stories and cast (existing check stays).
- Cost per Short (images + speech + model calls) recorded per episode; target under $0.50 after sprite sets exist.
- After two weeks of retention data: Shorts average view duration and swipe-away rate tracked per format.

## Status log
- **Step 0 done (14 Dec).** `.db_backup/` ignored. Nightly `pg_dump` (host binary, else `docker exec` into the
  Postgres container) at 02:50 IST in both schedulers, gzip, owner-only folder, newest 14 kept; `make backup`.
  `make cleanup-report` (dry run, JSON with every id and file) / `cleanup-apply --confirm <code>` (backs up first; the
  code changes when the contents change). Keeps published and waiting-to-publish episodes with their script, story,
  topic, files and analytics; removes the rest and orphan media files. `make eval-render` (test-set contact sheets +
  ratings.json) and `eval-compare`. `VIDEO_ENCODER=auto` → `h264_videotoolbox` when available, in every engine.
  Tests: 7 new. Not run against the real database (it was not running); run `make cleanup-report` and review it.
- **Step 1 done (14 Dec).** Sprite sets: 14 variants painted from the reference picture (refused without a
  reference-capable provider, and stopped if the provider falls back to the free illustrator part-way), cut out
  locally (border flood fill, `rembg` if installed), progress saved per variant (a retry resumes). The 2D engine
  draws cast members with a ready set from their sprites (pose/expression choice, open mouth when the voice is loud,
  breathing, walk/run bounce, jump arc, shadow, riders in vehicles); storyboard uses the same; scene cache key
  includes the sprites. Picture check: Gemini vision on one frame per scene; storybook places that fail are
  repainted (1x) and the scene redrawn; results in the QC report and on the episode page; a franchise look-alike
  fails QC, other misses are warnings (which already hold auto-publish). Storybook writers may use any place.
  Migration 014 (additive; up/down tested on SQLite). Tests: 17 new; frame check by eye (cutout clean, feet on the
  floor line). Not yet seen: real painted sprites (needs Gemini image billing or an OpenAI key).
- **Step 2 done (14 Dec).** Gemini embeddings (256 numbers) on stories and series topics; paraphrases dropped
  (0.88 across topics, 0.92 within a topic, 0.90 for topics; thresholds to tune from real data), old rows
  backfilled on first use, word checks still run without a key. Review labels each story's shape (conflict +
  resolution); the writer gets `avoid_shapes` and `previous_episodes`; a repeat of a recent shape is ranked down.
  Tests: 4 new with a fake meaning space.
- **Step 3 done (14 Dec).** `<storage>/audio-licenses.json` (exact paths or globs); synthesised cues count as
  generated; every render lists its audio and licences; unlicensed audio is a QC warning and a named reason that
  holds auto-publish. `make audio-check` (`--write-template` adds empty entries). Tests: 3 new.
  Note: with no registry yet, every render with music is held for manual approval until the files are listed.
- **Step 4 done (14 Dec).** Hero shots via Gemini Omni (request/response shape from the Omni docs; price per second
  is a setting because the pricing page could not be confirmed verbatim). Tests: 4 new with recorded replies.
  Not yet run for real (paid; needs FFmpeg here). A re-render pays again (hero clips are not cached).
- **Step 5 done (14 Dec).** Compilations: "Long video" on a series card → 16:9 video from ≥3 finished Shorts
  (blurred widened background, title card per episode, chapters in the description), its own long-form episode
  for approval. Normal render refuses it. Tests: 5 new (FFmpeg commands checked, not executed here).
- **Step 6 done (14 Dec).** Upload sends `defaultLanguage`/`defaultAudioLanguage` and a translation of title and
  description into the other language (`localizations`), made once per title and kept in the script. Tests: 3 new.
- **Suite (with a standalone FFmpeg build):** 275 passed. 2 fail on this machine because no local voice engine
  (espeak-ng/Piper) is installed; the original code fails them the same way. Real FFmpeg checks of the new code:
  `h264_videotoolbox` picked automatically; a compilation of three synthetic Shorts came out 1920x1080, 21.07 s
  (4+5+6 s + three 2 s cards), with audio, blurred side fill and a correct Hindi title card; a 16:9 hero clip was
  fitted to 1080x1920, exactly 4.0 s, no audio. Frontend not built here (no Node.js).
- **Follow-up (14 Dec, evening).** Owner enabled the YouTube Analytics API; Gemini only for now (OpenAI later).
  Checked with the real key: embeddings work (Hindi/English paraphrase 0.97, unrelated story 0.74, so the 0.88
  threshold separates them); vision works (picture check usable); Gemini images still return 429 (no image quota),
  so sprite sets and painted storybook places still need Gemini billing. Real backup made through Colima's docker
  (backup now also finds `~/.local/bin/docker` when a worker runs without the login PATH). Migration 014 applied
  to the real database. Cleanup dry run on the real data: keeps 11 published + 4 waiting-to-publish episodes;
  would remove 15 unused topics, 5 stories, 1 story run, 3 draft runs, no files (awaiting the owner's decision).
  Frontend: `tsc` clean, production build passes.
- **Follow-up (15 Dec).** Owner approved the cleanup: applied with its confirmation code after a fresh backup
  (removed 15 topics, 5 stories, 1 story run, 3 draft runs; published and waiting episodes kept; a second report
  finds nothing left). FFmpeg installed (static build in `tools/vendor/ffmpeg`, linked from `~/.local/bin`; the
  VideoToolbox encoder is picked). Voices installed: Kokoro (English and Hindi, `make local-ai` + `make models`) and
  Piper (`en_US-lessac-medium`, set in `.env`). Full backend suite: 278 passed, 0 failed. Music licences: `make music`
  writes 18 original tracks (3 per mood, about -20 LUFS) made by the app itself and registers them as "generated",
  so `make audio-check` reports nothing unlicensed. Still open: Gemini image billing or an OpenAI key (sprite sets,
  painted places); published videos' files are on the old Linux machine, so compilations of those need the files
  copied over.
- **Follow-up (15 Dec, later).** First real render on this Mac ("चीकू और गोलू की जादुई पेंसिल", 36 s, 43-55 s to
  render): picture check 6/6 (avg 98), mood music picked, all audio licensed, QC passed. Fixes from that render and
  from the first YouTube Analytics collection (11 videos, retention curves for 7):
  - Viewers leave at about 4-7 s, as the 5-7 s first scene ends (54% still watching at 8 s). New
    `analytics/dropoff.py` finds the drop point from the retention curves; it leads the Insights page, goes to
    the story writer as a performance note and to the script writer as `opening_rule` (first scene at most ~4 s).
  - The first scene now opens on a close-up of the first speaker with a push-in instead of a wide stage.
  - New drawable prop `pencil` (pen, crayon, brush, wand; "magic" ones sparkle): the story's magic pencil was
    missing and a carrot was shown instead.
  - Classic-pipeline renders use the mood music library when no `bed.mp3` is set.
  - Picture check retries once on a garbled reply; the scene cache now also hashes `shots.py` and `encoder.py`.
  - Hindi backup voice: Piper's Hindi voices are non-commercial (CC BY-NC-SA / IndicTTS licence), so they are not
    used. When the online Edge narrator fails, the offline Kokoro voice (Apache-2.0) takes over and the episode
    gets a warning, which holds auto-publish for a listen.
  Suite: 291 passed.

