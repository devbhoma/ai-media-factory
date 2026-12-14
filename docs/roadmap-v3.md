# Roadmap v3: original characters, generated visuals, diversity engine

Status: in progress (started 15 Dec 2026). Owner request: every video should feel like an independent
production, not a variation of one template. Completion is judged on rendered videos against the
acceptance criteria below, not on the pipeline running.

## 1. What the data shows (16 episodes, 15 Dec)

| Area | Finding | Root cause |
| --- | --- | --- |
| Format | 15 of 16 videos are `2d_animated` (procedural puppets) | Channel default format; picture formats need an image model and Gemini images have no quota (429) |
| Faces | 7 "human" characters share one face | `puppet_2d.draw_character` draws every character from ~10 hand-coded rigs (human, monkey, robot...); only colours and costume change |
| Places | 13 different place names, but the same drawn trees, hills and rooms | `build_stage_background` composes a few procedural elements per theme |
| Voice | One Hindi narrator in every video | Channel on pipeline v1 (single narrator); v2 has per-character voices but is off |
| Music | One track per mood | Library of 18 generated tracks; nothing tracks reuse |
| Text | Titles, names and places already vary; meaning-based duplicate checks exist (v2) | Not the main problem |
| Scenes | 4 to 7 scenes, 2-3 s cuts, but every cut shows the same stage from another zoom | Shots are camera crops of one procedural stage |
| Retention | Viewers leave at about 4-7 s (54% left at 8 s) | Long first scene and nothing new on screen (v2 analytics) |

The text side is mostly fine. The picture and sound side has a fixed vocabulary: a small set of
hand-drawn bodies, faces and scenery that every story is forced into. Changing colours or costumes
cannot fix that; the visuals must be generated per story.

## 2. Recommended stack for a 16 GB Mac mini M4

| Need | Choice | Why / licence |
| --- | --- | --- |
| Images, characters, places | **FLUX.2 Klein 4B** via mflux (MLX), 8-bit | Apache-2.0, runs locally, 4 steps, takes reference pictures (character consistency) |
| Second image model | Z-Image Turbo 6B via mflux | Apache-2.0, strong realism; for photo-real styles if Klein falls short |
| Cutouts | rembg (u2net), else the existing border key | MIT |
| Depth for 2.5D motion | Depth Anything V2 Small | Apache-2.0 (Small only; larger ones are non-commercial) |
| Motion | Own 2.5D engine: depth parallax, camera moves, cutout character motion, FFmpeg | Local, deterministic, cheap |
| AI video clips | Not locally (Wan/LTX on 16 GB: many minutes per second of video). Optional paid hero shots (Gemini Omni, built, off) | Cost/time |
| Narration and dialogue | Edge neural voices (free, online) + Kokoro (Apache-2.0, offline) | Already installed; pool of Hindi and English voices |
| Lip sync | Mouth animation on cutouts from the voice's loudness (existing visemes); true lip-sync models are CUDA-sized or non-commercial (Wav2Lip) | Honest limit |
| Music | Per-episode generated track (music_gen, seeded per episode) + licensed tracks | No licence risk |
| Similarity | Gemini text embeddings (built); image: perceptual hash + CLIP-style embeddings of character sheets and key frames | Local |
| Storage | Content-addressed cache (exists) + asset ledger table | |

Paid APIs only where they clearly beat local: Gemini/OpenAI images for reference-heavy edits if Klein's
consistency is not enough; Omni hero shots for one real motion shot per video.

## 3. Phases

### Phase A: local image engine (foundation)
- Install mflux + FLUX.2 Klein 4B; benchmark on this Mac (time and memory per 9:16 picture).
- New image provider `local` (text-to-image and reference editing), used by every picture format;
  falls back to Pollinations, then fails clearly. Per-picture time and count limits.
- Acceptance: a 9:16 picture in under 60 s; same character recognisable with a reference.

### Phase B: per-video visual bible and characters
- Before pictures: choose a visual style, palette and lighting for the video from a style pool, avoiding the
  styles of the last N videos (series keep theirs).
- Every named character gets a generated design (description, then a reference sheet on a plain
  background, cut out). Series cast keeps its locked reference; everyone else is new per video.
- Acceptance: no two unrelated videos' main characters closer than the image-similarity limit; the same
  character across shots above the consistency limit.

### Phase C: generated cinematic format (shots from the script)
- Shots from narration length (one key picture per 2-3 s, not a fixed scene count); each shot names who,
  where, what happens, shot size and camera move; first shot follows the drop-off rule.
- Key pictures made with the character references; 2.5D motion (depth parallax, camera moves), cutout
  characters with breathing, gestures and mouth movement while speaking; transitions by story beat.
- Picture check per shot, regenerate a failed shot (retry limit), then hold for review.
- Acceptance: at least 3 shot sizes per video, no picture on screen over 4 s without motion or a cut,
  picture check average 80+ with no shot under 60.

### Phase D: voices and audio
- Pipeline v2 for the channel (per-character voices, emotion, pace); voice casting from a pool by age,
  gender and personality, avoiding the narrator voice of the last N videos.
- A new music track generated per episode (mood, tempo, key from the story), music ducked under speech.
- Acceptance: loudness -14 +/- 2 LUFS, music at least 12 dB under speech, no narrator voice reused in 3
  consecutive unrelated videos.

### Phase E: diversity engine and quality gates
- Asset ledger: topic, story, character design, place, style, palette, voice, music, shot pattern per
  episode with embeddings or hashes; checked before generation, reported after.
- Quality report with measurable scores; failed gates regenerate the affected part (max retries, cost
  cap per video), else hold from auto-publish with reasons.

### Phase F: test campaign
- Render at least 6 test videos across categories and styles; review the frames and audio; compare with
  the old videos (contact sheets, scores); fix and repeat until the criteria pass.

### Phase G: long videos (2-5 min)
- Same pipeline with chapters and more shots; after the Shorts path passes.

## 4. Cost and time controls
- Local pictures cost nothing but time: target under 15 min per Short on this Mac.
- Limits: pictures per video, regenerations per shot (2), re-renders per video (1), paid spend per video.

## 5. Status log
- 15 Dec: analysis above; mflux 0.24 installed in `tools/vendor/mflux-venv`; FLUX.2 Klein 4B downloading.
