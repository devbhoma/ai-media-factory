# Autopilot: running the channel with one daily check

This page explains how the desk runs on its own, what still needs you, and how to set it up on the Mac mini.

## The daily loop

At the **run hour** (Setup → Autopilot, IST) the autopilot:

1. **Researches** today's trends if that has not happened yet.
2. **Accepts topics.** It takes research topics that score at least the minimum (default 75). When research is thin, it tops up from the built-in evergreen catalog.
3. **Writes story ideas** for the topics that are due and approves those that pass the quality flags and the minimum score.
4. **Drafts scripts**, up to the per-run limit.
5. **Checks fact claims** with a second model pass, approves the scripts, and **renders** them, up to the per-run render limit.
6. **Releases each finished video:**
   - **Auto-publish on:** a video that passed QC and has no doubtful fact claims is uploaded and scheduled into the next free publish slot.
   - **Auto-publish off, or something needs a human:** the video waits in the **Inbox** with the reason.
7. **Collects analytics** at 20:00. YouTube data settles in about 2 days, so each window is stored only after that. Results feed topic scoring, the "auto" format choice, and the hooks and patterns given to the script writer.

Everything stops at the **monthly budget** (if set); you get an alert when it is reached.

## The Inbox

The Inbox is the home page and lists only things that need you:

| Item | What to do |
|---|---|
| Video ready | Watch it, then **Approve & schedule** (next free slot), pick another time or visibility, or **Send back** to edit the script. |
| Script to approve | Autopilot could not approve it, for example because a Hindi line is not in Devanagari. Open it, fix it, then **Approve & render**. |
| Story to approve | Only when a topic requires story review. **Approve & draft script** does both. |
| New topics | Only when auto-accept is off. Accept or dismiss them in bulk. |
| Failures | Retry a failed render or upload, or open a failed draft. |
| Alerts | Expired YouTube sign-in (**Reconnect YouTube**), quota used up, budget reached, work that stopped and was recovered. |

## Key settings (Setup → Autopilot)

- **Autopilot:** the master switch. Nothing runs on its own while it is off.
- **Auto-publish:**
  - **On:** videos that pass quality and fact checks publish to the next slot.
  - **Off:** they wait for **Approve & schedule**.
- **Publish slots (IST)**, for example `12:30` and `18:30`: one video per slot. Add slots to publish more per day.
- **Default visibility:** `scheduled` is recommended. It uploads as private and YouTube makes the video public at the slot time.
- **Fact check:**
  - `llm`: only doubtful claims need you.
  - `review`: every video with fact claims waits for you.
  - `off`: trust the script.
- **Limits:** maximum scripts and renders per run, and the monthly budget.

## Formats (all video types)

Every format is listed in `backend/app/modules/video_types/registry.py`, together with the engine that draws each kind of scene.

The format for a script is decided in this order:
1. Chosen for this draft.
2. Story.
3. Topic.
4. Format profile.
5. Category.
6. Channel default.

If the result is **Automatic**, the chooser picks the format whose published videos beat the channel's average views, using only formats with at least `PATTERN_MIN_VIDEOS` videos. It still tests other formats part of the time (`explore_ratio`). Each script records the format it used and why (`content_config.format_choice`).

## Language

Hindi is the default for a new channel (`DEFAULT_CHANNEL_LANGUAGE=hi`). When a story idea clearly works better in English, the writer can propose English with a reason. The idea then carries a per-story language override, and the Stories page shows an **EN suggested** badge.

## Running it on the Mac mini (production)

Keep `RUN_JOBS_INLINE=true` in `.env`, then run these alongside the API and the dashboard:

```bash
make up        # Postgres + Redis
make worker    # AI writing and renders one at a time, uploads, periodic jobs; watch it in the Control room
```

Checks and recovery:
- `GET /api/health` and `/api/ops/status` report worker heartbeats, YouTube quota and storage.
- A sweeper runs every 5 minutes. It marks renders, uploads and autopilot runs that stopped reporting progress as failed, so they show up in the Inbox for retry.
- 14 days after publishing, intermediate audio and scene images are deleted (`PUBLISHED_ASSET_RETENTION_DAYS`). The MP4, thumbnail and captions are kept.

## YouTube limits to know

- **Upload quota:** the Data API quota is 10,000 units a day per Google Cloud project. An upload with a thumbnail costs about 1,650, so about 6 uploads a day. The desk counts usage and refuses uploads it cannot afford. You can request a higher quota from Google.
- **Private-only uploads:** projects that have not passed Google's API audit can only upload **private** videos. Until the audit is approved, scheduled and public uploads stay private. Apply for the audit before relying on auto-publish.
- **Weekly sign-out:** if your OAuth app is in "Testing" status, its sign-in expires after 7 days and you will see a **Reconnect YouTube** alert each week. Publish the OAuth app to stop that.
