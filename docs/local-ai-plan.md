# Hybrid AI plan: local and cloud models side by side

Status: approved 25 Dec 2026. Disk cleanup done; Phase 0 code written; Phases 1 and later not started.
Builds on [roadmap-v3.md](roadmap-v3.md), which brought in the local picture model.

## 1. Verdict

**Feasible, and worth doing for pictures. Not worth doing for everything.**

1. The app is already hybrid. Pictures (FLUX.2 Klein), Kokoro voices, Whisper timings, music and rendering can
   all run on this Mac today.
2. Almost all the money goes on one thing: Gemini pictures for the Bhakti episodes, about **$1.13 an episode**.
   A local picture model is already installed, but the app tries Gemini first.
3. Writing costs about **6 cents a script**. A local model that fits 16 GB will probably write weaker Hindi
   comedy, and the show depends on that. Keep story and script writing in the cloud; use local as the backup.
4. So: fix cost tracking, move pictures local if they pass a side-by-side test, then add Ollama for small text
   jobs and for when Gemini is down or out of credit. Skip ComfyUI and local video on this Mac.

Expected bill for the three-show schedule: **about $25 a month now, about $5–6 with local pictures.** Moving all
text and checks local as well would save only those last few dollars, at a real risk to quality.

## 2. What it costs now

From the `api_usage` table, 11–25 Dec, repriced with Google's official rates.

| Work | Volume | App recorded | Repriced | Note |
| --- | --- | --- | --- | --- |
| Pictures (Gemini) | about 231 in 8 Bhakti episodes | $4.62 | **about $9.00** | set to $0.02 a picture; real price $0.039 |
| Text (stories, scripts, topics) | 1.9M tokens, 63 scripts | $0.47 | **about $3.90** | at January rates; excludes thinking tokens |
| Picture checks | 663 frames, 23 episodes | $0.12 | **$0.35–0.73** | range: token split not stored |
| Voices (Edge, Kokoro) | about 730 calls | $0 | $0 | |

**The app under-reports spend by about 2.6 times.** Causes:

- Flash-Lite is priced at $0.10 in / $0.40 out per million tokens; the real rate is $0.30 / $2.50.
- The story model has no rate of its own, so it is priced as Flash-Lite. `gemini-3.5-flash` requests are now
  routed to `gemini-3.6-flash`: $0.75 / $3.75 until 31 Dec, then **$1.50 / $7.50 from 1 January 2027**.
- Thinking tokens are billed as output but the app does not count them, so real text cost may be higher still.
- Storybook pictures are always logged as $0, even when Gemini draws them.
- The calls that describe each Bhakti shot for the picture model were not logged at all.

**Monthly estimate** (about 60 episodes, 17 of them Bhakti): pictures $19–20, text about $4, checks $1–2.
Text could run higher in months with many rejected drafts.

**Deadline:** `gemini-2.5-flash-image`, the current picture model, shuts down on **15 March 2027**. Google's
replacement is `gemini-3.1-flash-lite-image` at $0.0336 a picture.

## 3. What this Mac can run

M4, 16 GB shared memory, about 155 GB free disk, Colima (Postgres, Redis) limited to 2 GB. With macOS and a few apps
open, about 9 GB is left for AI. That number decides most of this plan:

- **One large model at a time.** FLUX needs about 7 GB; a 9–12B text model needs 8–9 GB. Loading both causes the
  swapping that has already made renders fail.
- **Local text is slow.** Estimate for a 12B model: 10–15 tokens a second. A scene-data call returns about 5,500
  tokens, so 6–9 minutes an attempt, up to three attempts. Today's 90-second timeout would stop every one.
- **Local pictures:** 35–70 seconds each when idle (measured). An episode uses about 29, so 17–34 minutes, and
  two to three times longer if memory is short.

### Storage rules

- Install nothing until its phase starts, and only what that phase tests. Phases 0–2 install nothing.
- Everything AI-related stays in the project folder (`tools/vendor`, `storage/models`), so removing it is one delete.
- One text model stays on disk. Test candidates one at a time and delete the loser the same day.
- Keep only the 4.3 GB compressed FLUX copy. The 16 GB original is needed only to rebuild it.
- Stop and ask if free disk would fall below 50 GB.

Cleanup on 25 Dec cut disk use by about 18 GB (69 to 51 GB used): the FLUX original, an unused Whisper model, and
package download caches.

## 4. Your proposals

| Proposal | Recommendation | Why |
| --- | --- | --- |
| **Ollama for text** | Yes, for small jobs and as backup | Simple to run, enforces JSON structure. Final Hindi writing stays in the cloud unless it wins a blind test |
| **ComfyUI + Stable Diffusion** | No, for now | The app already drives FLUX.2 Klein (Apache-2.0) through mflux, built for Apple chips, with character reference pictures. ComfyUI adds a second server and gives no gain we can use today. Reconsider for custom LoRA styles or an NVIDIA machine |
| **Kokoro voices** | Keep as is | Already installed. Few Hindi voices and no emotion control, so it is the backup, not the lead |
| **Local video models** | No on 16 GB | Published Mac timings run from minutes to over an hour for a few seconds of video, mostly on bigger Macs. Cinematic shorts also performed worst on the channel. If one shot needs motion, Gemini Omni costs about $0.07 a second and is already built (off) |
| **Local visual validation** | Later, if at all | Costs 2–3 cents an episode. Checks run after each shot, so a local checker would keep swapping places with FLUX in memory |
| **AI for analytics** | Numbers stay in code | Code does the arithmetic; a local model can write the weekly summary in plain words |

### Models to test

| Job | First choice | Alternative | Licence |
| --- | --- | --- | --- |
| Small text jobs, backup writer | `gemma4:12b` (7.7 GB) | `qwen3.5:9b` (6.6 GB); `gemma4:e4b` (6.6 GB) | Apache-2.0 |
| Pictures | FLUX.2 Klein 4B, 4-bit (installed) | Z-Image Turbo | Apache-2.0 |
| Similarity (duplicate stories) | Keep Gemini embeddings | `bge-m3` on Ollama (1.2 GB) | check before use |
| Expressive Hindi voice | Indic Parler-TTS (environment installed; you must accept its terms on Hugging Face) | svara-TTS v1 | Apache-2.0 |

No source I found measures Hindi comedy writing on these models, so Phase 3 tests it on your own scripts.

**Voice risk:** most narration uses Edge voices through an unofficial route to a Microsoft service. It is free
but can stop without notice. That, not cost, is the reason to test a better local Hindi voice.

## 5. Which model does what

| Task | First | Then | If all fail |
| --- | --- | --- | --- |
| Stories, script lines | Gemini Flash | Gemini Flash-Lite | local, marked "needs review", never auto-published |
| Scene data, script review, fact check | Gemini Flash-Lite | local (scene data only) | stop with a clear message |
| Topic and category ideas | local | Gemini Flash-Lite | skip |
| Title/description translation | local | Gemini Flash-Lite | publish without it |
| Pictures: painted places | local FLUX | Gemini | Pollinations, as today |
| Pictures: characters, Bhakti | local **if it passes Phase 2** | Gemini | stop with a clear message |
| Picture check | Gemini Flash-Lite | none | skip and flag, as today |
| Voices | Edge | Kokoro, same gender and age | stop |

Every task also gets a mode: **Cloud first, Local first, Local only, Cloud only**.

## 6. How it fits the code

Most text calls already go through `maybe_llm()` and most pictures through `image_provider_for()`, so this
extends existing seams. With no routes set, behaviour stays exactly as it is today.

1. **Task router** (`app/integrations/ai_router.py`). Callers ask for a task (`script.write`, `topic.suggest`)
   and get an ordered list of providers. `maybe_llm(purpose)` stays as a thin wrapper, so call sites move one by one.
   Routes live in a JSON column on the channel, with defaults in code.
2. **`OllamaLLM` client** next to `GeminiLLM`, using Ollama's native API. It sets the context size explicitly
   (long prompts can otherwise be cut without an error), passes a JSON schema, and has its own long timeout.
   Pointing the OpenAI settings at Ollama would work without code, but would move *every* text task at once.
3. **One GPU lock for the whole Mac.** Today's lock covers one process; the API and a worker could each load a
   model. A file lock plus "unload the other model first" prevents that.
4. **Work in batches:** write text, unload; draw all pictures, unload; then render.
5. **Fallback rules.** Extend `FallbackLLM` to local and cloud. Also fall back on "credit used up" (HTTP 402),
   which today counts as a permanent error and stops all writing, as it did on 17 December.
6. **Honest records.** Store model, input, output and thinking tokens, seconds, and whether a fallback was used.
7. **Workspaces.** Local models serve only your own workspace until there is a queue, so other users of the app
   can't tie up your Mac.

## 7. Phases

Times are my working time; downloads, renders and your reviews come on top and take most of the elapsed time.

### Phase 0: true costs (do first, about 5 minutes)
- Per-model price table with dates; count thinking tokens; log storybook pictures correctly.
- Reprice past rows where the split can be recovered; mark the rest as estimates.
- Monthly budget alert on the corrected numbers.
- **Done when** a day's recorded cost is within 10% of Google AI Studio's billing page.

### Phase 1: pictures can be set to local (about 5 minutes)
- Add "Local pictures" to Settings. The render code supports it, but Settings neither offers nor accepts it.
- Local-first mode with Gemini as backup, plus a per-show override.
- Mac-wide GPU lock and a free-memory check before a render starts.
- Replace the picture model that shuts down in March.
- **Done when** an episode renders with $0 of pictures, and unset channels behave as before.

### Phase 2: picture quality test (about 5 minutes, plus 1–2 hours of rendering)
- Re-render three existing Bhakti episodes with FLUX, outside the channel. Compare side by side with Gemini.
- Judge: same face across shots, correct iconography, hands and faces, stray text, minutes per episode.
- **Decision (yours):** all local, or Gemini for character shots and FLUX for places. Expect the split to be the
  likely fallback, because deities leave little room for drawing mistakes.

### Phase 3: Ollama and the Hindi test (about 10 minutes, plus downloads and test runs)
- Install Ollama; add `OllamaLLM` and the task router.
- `eval-llm` command: replay 20 past topics through Gemini, `gemma4:12b` and `qwen3.5:9b`. Measure valid JSON,
  language errors, script-check failures and seconds. You rate the lines without seeing which model wrote them.
- **A task moves local only if** at least 95% of replies are valid within two tries and you rate it no worse.

### Phase 4: switch small jobs and turn on the backup (about 10 minutes)
- Move topic ideas, categories, translation and the weekly summary, each only if it passed Phase 3.
- Local backup writer for outages, with "needs review" on anything it writes.
- "AI models" page: mode per task, installed models, a test button, cost and speed for each.
- **Done when** a script can be written with the Gemini key removed, and is held for review.

### Phase 5: voices (optional)
- Test Indic Parler-TTS and svara-TTS on 20 real lines, including child voices, against Edge and Kokoro.
- **Adopt only if** you prefer it by ear and it speaks a script in under 5 minutes.

### Phase 6: bigger hardware (only if the need changes)
- Local video, a 27–35B writer, or a checker loaded beside FLUX need roughly 48 GB or more, or an NVIDIA machine.
- At about $25 a month of API cost, savings alone would not repay one for years. Rent a cloud GPU by the hour to
  try it first.

## 8. Risks

| Risk | Handling |
| --- | --- |
| Local renders slow down or fail | Memory check, one model at a time, Gemini as backup, render overnight with the Mac kept awake |
| Drawing 29 pictures takes over 45 minutes | The Celery render limit is 45 minutes in total; raise it for local-picture renders. The sweeper only acts on 45 minutes without progress |
| Weaker content hurts the channel | Blind test per task; backup writing never auto-publishes |
| Changing the embedding model breaks duplicate detection | Store the model name with each vector; re-embed everything when it changes |
| New models change licence | Record the licence for each model; commercial-use licences only |

## 9. Results (25 December 2026)

Three new episodes were made from topic to video with the Gemini key removed. Paid API cost: $0. The voices still
come partly from Microsoft Edge, which is free but needs the internet.

| Episode | Length | Render time | Result |
| --- | --- | --- | --- |
| Bunty: cricket coach | 25 s | 74 s | Good |
| Gaming Squad: the missing router | 35 s | 55 s | Good. The story is about a router, but no router is drawn |
| Bhakti: Hanuman meets Ram | 46 s | 40 min | First version: about 9 of 20 pictures wrong |
| The same, one person per picture | 46 s | 19 min | All 20 pictures show the right person; one has a small drawing mistake. Nobody is seen together, so Hanuman carrying the brothers is told but not shown |

- **Writing** (`gemma4:12b`): 1 of 4 test scripts passed at first, 4 of 4 after the fixes. A script takes 4–8 minutes.
- **Bhakti pictures** (FLUX.2 Klein 4B): style and places now hold. What failed was several people in one
  picture: Laxman drawn twice, Hanuman with Ram's face, the monk beside Hanuman although they are one person.
- **Picture check:** in a separate test it found 7 of 11 bad pictures. In the Hanuman episode it passed 18 of 20,
  so it missed most of the wrong ones. It cannot replace a person looking at each Bhakti video.
- **Thumbnails** are now drawn from the video's own characters, with correct Hindi.

**Recommendation:** use local AI for Bunty and Gaming Squad. For Bhakti, one person per picture fixed the wrong people
in the first episode tried. Look at each Bhakti video before publishing, because the check passes most mistakes.

**Three older Bhakti episodes drawn again, one person per picture** (26 Dec; judged from 24 frames of each video;
sheets and videos in `storage/local-ai-test/`, names ending `-before`, `-after`, `-new`):

| Episode | Time | Better | Still wrong |
|---|---|---|---|
| Shabari | 14 min | Ram no longer drawn twice, no extra head | Ram is never seen eating the berries; the person in the last picture is unclear |
| Sita's ring | 34 min | Hanuman now sits in the tree | Hanuman drawn twice in two pictures, a loose hand in one, the ring is not clearly shown |
| Krishna | 25 min | No neon signs, no double Krishna, no broken mouth picture | Yashoda hugs an ordinary baby, not blue Krishna; the universe is behind him, not in his mouth |

All three passed the automatic check, with warnings on two. Result: cleaner, but the most important moment of each story
is missing or wrong. Not ready to publish without fixing those pictures.

## 10. Decisions needed

1. **Decided 26 Dec 2026:** every show on the live channel uses local AI, with no Gemini top-up planned.
   Old settings: `storage/backups/channel-ai-before-20261226.json`.
2. Bhakti also stays on local AI. Look at each Bhakti video before publishing.
3. Merge the `hybrid-ai` branch?

## Sources

Prices and shutdown dates: [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing),
[Gemini deprecations](https://ai.google.dev/gemini-api/docs/deprecations). Model sizes:
[Gemma 4](https://ollama.com/library/gemma4/tags) and [Qwen 3.5](https://ollama.com/library/qwen3.5/tags) on Ollama.
[Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs). Mac video timings:
[LTX-2 and Wan 2.2 on M1 Max](https://lilting.ch/en/articles/ltx2-wan22-mac-local-video-gen),
[Local video on Mac](https://modelfit.io/guides/local-video-generation-mac/). Voices:
[Indic Parler-TTS](https://huggingface.co/ai4bharat/indic-parler-tts),
[svara-TTS](https://huggingface.co/kenpath/svara-tts-v1). Usage: this app's database, 25 Dec 2026.
