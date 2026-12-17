# Video templates and styles: analysis and implementation plan

Status: proposal, 16 Dec 2026. No code changed yet. Builds on [roadmap-v3.md](roadmap-v3.md)
(local pictures, cinematic shots, design fingerprints), which is partly done.

Goal: the user picks a ready-made **video template** (for example "Toon explainer" or "3D cutaway
explainer") before a video is made. The template fixes the video's visual identity: art style,
character design rules, places, camera and motion, captions, voice and music. Every video made from it
still gets new characters, places and story beats.

---

## 1. Reference videos

### What this analysis is based on
Only each video's title, channel and thumbnail frame were analysed. Downloading the videos was blocked in
this session, so motion, pacing, cut rate, caption timing and audio have **not** been checked yet. Those
come from a frame-by-frame pass in Phase 0 once the download is approved. Style judgements below are
reliable. Statements about motion are inferred from the style and marked "(to verify)".

| # | Video | Channel | Topic (from title) |
|---|---|---|---|
| 1 | XRVbtIMZIoQ | (निर्माण) | A 20,000-litre water store hidden under sand (Hindi) |
| 2 | mBwbw7d4XK8 | Desi Cartoon Bunkers | Why 1,000 holes in a new bridge (Hinglish) |
| 3 | XyOAhn8iutM | So Basicalli | Temple flowers turned into ₹1 lakh a month (Hindi) |
| 4 | 7n0Y1CZtmhM | TrackyTanks | Tank cartoon |
| 5 | PDuY7QY-BhQ | PRIME _X | "Funny short" (carries an @ricoanimations watermark) |
| 6 | O-CY4Rpr-kk | AnimoraVerse | Why Indian railway tracks are so wide (Hindi) |
| 7 | juvppSPJDKU | Rico Animations | "Sweet dreams!" meme |
| 8 | xgiBg316kEA | Whyalaya | 300 village women rebuilt a bombed runway |
| 9 | kbxUtvHCA9M | Doggy secret gaming | Meme (carries an @ricoanimations watermark) |

Videos 5 and 9 look like re-uploads of Rico Animations' work (the original creator's watermark is on the
frame). Treat them as examples of that style, not of a channel strategy: re-uploading others' work is
what YouTube's reused-content policy demonetises.

### Four style families

**A. Toon characters in 3D-rendered places: "why/how" explainers** (videos 2, 3, 6, 8; the biggest group)
- **Characters:** very simple flat 2D figures with thick black outlines, flat or lightly shaded colour, a
  big round head, a minimal face (eyes, brows, mouth) and thin stick or tube limbs. Identity comes from
  clothing and accessories (cap, sari, glasses, moustache, hat) and from facial expression.
- **Places:** detailed, textured, lit 3D environments, apparently rendered (Blender-style): bridges,
  railway tracks, lanes, runways, with real perspective, shadows and depth of field. The flat character
  is composited into the 3D world and casts a soft shadow.
- **Text:** one or two words at a time, bold white with a dark outline, low-centre of the frame, synced
  to speech. Hindi or Hinglish narration (to verify).
- **Story:** a curiosity question in the title ("Why…?", "How…?"), Indian civic, engineering or history
  facts, told through a small cast with comic reactions.
- **Production:** the expensive part (the 3D places) is reused and re-lit. The characters are cheap to
  animate (a few joints, swapped faces). That is how such channels publish daily.

**B. Stylised 3D cutaway explainer** (video 1)
- **Look:** a soft 3D look (clay or low-poly materials, simple figures), shown as a cross-section of the
  ground, a well or a building.
- **Information graphics:** a measurement ruler, a label pill ("5 मीटर"), a word caption.
- **Story:** a step-by-step reveal of how something works, building up layer by layer.

**C. Object-as-character cartoon** (video 4)
- **Look:** clean vector cartoon with outlines and smooth gradients. The vehicle itself is the character
  (an eye in the turret, a sweat drop), with fire and smoke effects and a painted sunset backdrop.
- **Story:** a recurring series character, small battles, transformations and upgrades. Kid and teen
  appeal, works without language.

**D. Hand-drawn meme comedy** (videos 5, 7, 9)
- **Look:** loose line art, a muted pastel palette, almost empty backgrounds, one prop for context (an
  alarm clock, a tree, a car).
- **Expressions:** very exaggerated (huge eyes, bloodshot eyes, wide grins) and drawn per frame.
- **Story:** relatable everyday situations, a punchline in 10–20 s. Text tags ("2024"). Probably music
  and sound effects only, no narration (to verify).

### Lessons from the references
1. **Each successful channel keeps one recognisable house style.** Variety comes from story, place and
   cast, not from changing the art style every video. Today our cinematic format does the opposite: it
   picks a different art style per video from a pool (section 3).
2. **Simple characters and rich places is the winning trade-off** for daily publishing. Simple characters
   are easy to keep consistent and to animate procedurally. Rich places carry the production value.
3. **Word-by-word captions** and **information callouts** (rulers, labels, arrows) are part of the style,
   not decoration.
4. None of the references are realistic, anime or cinematic live-action. Those styles are in the plan
   because they were requested, but they have no reference here to measure against.

### Originality rules (built into every template)
- **Character design rules are our own.** Templates describe a design language (proportions, line,
  face type), never "like channel X". Prompts must never name channels, shows or creators. The
  existing franchise-name checks extend to template text.
- **Every character and place is generated per story.** Repeats inside the channel are already caught
  by the design fingerprints in `diversity.py`.
- **Nothing in the pipeline uses the reference videos' frames.** The analysis frames are kept out of
  `storage/`.

---

## 2. Recommended built-in templates

Each template names an **engine** (how frames are made) and a **style spec** (what they look like).
Times are for a 45 s Short on the 16 GB Mac mini; see section 6.

| Template | Inspired by | Engine | Characters | Places | Est. render |
|---|---|---|---|---|---|
| **Toon explainer on 3D places** | A | `toon_on_plate` (new; extends storybook) | Procedural flat rigs from a character grammar (own design: head shape, face set, outfits) | Generated "3D render" plates, one per place, depth parallax | ~7–9 min |
| **3D cutaway explainer** | B | `cinematic` + callout layer | Simple clay or low-poly figures from a reference sheet | Cross-sections, cutaways | ~15–20 min |
| **Object hero cartoon** | C | `cinematic` (vector) + cutout sprites + FX | Things as characters: vehicles, appliances, robots | Painted vector backdrops | ~12–15 min |
| **Line-art meme comedy** | D | `cinematic` (line art) + expression sprites | Loose line-art figures with exaggerated expression variants | Near-empty pastel stage, one prop | ~8–12 min |
| **Kids 3D adventure** | existing | `cinematic` | Rounded stylised 3D | Lit 3D worlds | ~18–20 min |
| **Storybook** | existing | `storybook` | Locked series cast | Painted places | ~6–8 min |
| **Motion-graphics explainer** | existing | `motion_graphics` | Icons, no characters | Geometric canvas | ~2 min |
| **Cinematic realistic** | requested | `cinematic` (photoreal) + optional cloud hero shot | Realistic adults (no real people) | Photographic | ~18–22 min |
| **Anime** | requested | `cinematic` (cel anime) | Anime-style designs | Painted anime backgrounds | ~18–20 min |
| **Clay / paper-cut** | requested | `cinematic` | Clay or paper figures | Miniature sets | ~18–20 min |

**Start with "Toon explainer on 3D places" and "3D cutaway explainer".** They match the channel's
Hindi explainer topics and the biggest reference group. The toon explainer is also the fastest to
render: a few pictures per video instead of one every 2.5 s.

---

## 3. The current pipeline and its limits

What exists already:
- **Engines:** eight renderable video types in `video_types/presets.py`: procedural 2D puppet, cartoon,
  CPU "3D", motion graphics, image Ken Burns, image-to-video 2.5D, storybook, hybrid.
- **Cinematic format** (`video_rendering/cinematic.py`): a per-video visual bible (style, palette,
  lighting), a character design sheet per character, shots planned every ~2.5 s, a per-shot picture
  check with redraws.
- **Characters:** reference pictures, sprite sets (about 14 posed cutouts per cast member,
  `image_generation/sprites.py`), locked series cast, mouth movement from voice loudness.
- **Local pictures:** FLUX.2 Klein 4B (4-bit) through mflux. Optional cloud hero shots (Gemini Omni),
  off by default.
- **Settings layers:** channel → category → content profile → topic → story (`content_config`). The
  "Content profiles" page (`/templates`) stores preferences such as `production_style` and
  `visual_style`.
- **Quality and variety:** design fingerprints, recent-look avoidance, picture checks, loudness and
  quality reports.

Limits that block a template system:

| # | Limit | Where | Effect |
|---|---|---|---|
| 1 | **The chosen style is ignored at render time.** The renderer never reads `visual_style` or `production_style`. The cinematic engine picks a random style from its own pool (`choose_bible`), and the `locked=` series look is never passed in. | `video_rendering/service.py` (`cinematic_scene`), `cinematic.choose_bible` | A user who picks "Cartoon comedy" can get watercolor or photoreal |
| 2 | **Styles are hard-coded in three places:** cinematic `STYLES`, storybook `STYLE`, the procedural engines. | `cinematic.py`, `storybook.py`, `engines/*` | A new style means a code change; no single source of truth |
| 3 | **Three overlapping concepts:** video type (engine), content profile (preferences), visual bible (per-video look). None stores a full visual identity. | presets, `ContentTemplate`, cinematic | Users can't pick a "look" and get it |
| 4 | **Autopilot ignores profiles.** Only topics added by hand carry a profile. | `content_planning.add_topic` | Automated videos never use a template |
| 5 | **No previews.** You only see a style after a full render. | UI | Picking a template is a guess |
| 6 | **Drawn captions are per beat, and Pillow can't shape Hindi.** The v2 pipeline already aligns words (`beat_words`, MLX Whisper) for the SRT file, but the burned-in strip shows the whole beat, and Pillow here has no text shaping, so matras come out wrong. | `overlays.py`, `captions.py` | Can't match the references' caption style. Fixed in Phase 2: word captions are burned with FFmpeg libass |
| 7 | **No information-graphics layer:** rulers, labels, arrows, cutaways on top of scenes. | | Explainer templates look weaker |
| 8 | **The procedural characters are few and alike:** about 10 hand-coded rigs, the same face (roadmap-v3 finding). | `puppet_2d.draw_character` | The toon template needs a character grammar first |
| 9 | **The cinematic format is slow:** ~16–19 min per Short, many more under memory pressure. | local FLUX | Long-form at this density is not practical |
| 10 | **No long-form path** (roadmap-v3 Phase G not started). | | Shorts only |
| 11 | **No reproducibility:** an episode doesn't record the exact template settings it was made with. | | Can't compare or re-render faithfully |

---

## 4. Models, libraries and tools

All local and commercially licensed unless marked. Most are already installed.

| Need | Choice | Status | Notes |
|---|---|---|---|
| Pictures (plates, sheets, shots) | FLUX.2 Klein 4B, 4-bit, mflux | installed | Apache-2.0; takes reference pictures; 35–70 s per 576×1024 picture |
| Photoreal option | Z-Image Turbo 6B (mflux) | not installed | Apache-2.0; only if Klein's realism falls short; benchmark first (memory) |
| Upscale to 1080×1920 | Real-ESRGAN (ncnn/MLX port) or Lanczos + sharpen | evaluate | BSD; pictures are drawn at 576×1024 to fit 16 GB |
| Depth for parallax | Depth Anything V2 **Small** | planned (v3) | Apache-2.0 (Small only; larger sizes are non-commercial) |
| Cutouts | rembg (u2net), else border flood fill | exists | MIT |
| Procedural characters | PIL rig engine (`puppet_2d`, `entities_2d`), extended with a character grammar | exists | Free and fast |
| Compositing, transitions, effects | FFmpeg + PIL; transitions with the FFmpeg `xfade` filter | exists | Add a transition library per template |
| Word timings | Already there in v2: forced alignment with MLX Whisper (`beat_words`) | existing | MIT |
| Voices | Edge neural voices (online) + Kokoro (offline) | exists | Per-template voice casting rules |
| Music | `music_gen` per episode + licensed library | exists | Per-template mood pool |
| Sound effects | Existing `sfx.py` + a licensed comedy and impact pack | extend | Record each sound's licence in `audio_licences.py` |
| Style check | Gemini vision (existing picture check) asked "does this frame match the template's style?" | extend | Small cost per check, tracked in Costs |
| Real motion (optional) | Gemini Omni hero shots | built, off | Cloud, priced per second; budget cap per video exists |
| 3D places, later option | Blender (headless, EEVEE on Metal) with a small kit of own or CC0 assets | not now | GPL tool, but rendered output is free to use; only worth it if generated plates fall short |

**Not recommended locally:** Wan or LTX-style video models on 16 GB (many minutes per second of video,
memory swapping), and Wav2Lip-style lip sync (non-commercial licence, CUDA-sized). Re-check when the
hardware changes.

---

## 5. Design

### 5.1 One concept: Template
Merge "content profile" and "video type" into **Template**: what the user picks, previews, copies and
customises. A template has two parts:
- **engine:** one of the existing renderers, or the new `toon_on_plate`;
- **spec:** a versioned, validated JSON style spec (below).

The settings layers stay as they are (channel → category → **template** → topic → story); the template
takes the profile's place in that chain. Per-video variety happens **inside** the template's pools, so a
video's look is always the template's look.

### 5.2 Style spec (Pydantic `TemplateSpec`, `schema_version: 1`)

```yaml
look:
  art_style: "flat 2D characters with thick outlines composited into soft-lit 3D-rendered places"
  avoid: "photographic faces, text in picture, watermarks"
  palettes: [warm afternoon, monsoon greys and greens, festival brights]   # per-video variety
  lighting: [soft daylight, golden hour, overcast]
  line: thick_black | thin | none
  resolution_draw: [576, 1024]
characters:
  source: procedural_rig | reference_sheet | sprite_set
  grammar:                     # design language, not a copied design
    head: [round, pill, square-rounded]
    face_set: minimal_brows_mouth
    limbs: tube
    identity_from: [outfit, headwear, hair, accessory, skin_tone]
  expressions: [neutral, surprised, smug, worried, laughing, angry]
  diversity: {min_new_per_video: 2, skin_tones: all, ages: [child, adult, elder]}
places:
  source: generated_plate | generated_per_shot | flat_stage
  style: "stylised 3D render, depth of field, soft shadows, no people"
  per_place: 1                 # plates reused across shots of that place
  depth_parallax: true
  cutaway_allowed: false
camera:
  shot_mix: {wide: 0.3, medium: 0.4, close: 0.2, detail: 0.1}
  avg_shot_s: 2.5
  moves: [push_in, pan, drift, shake_on_impact]
  transitions: [cut, whip, zoom_punch, match]
  hook: {first_change_by_s: 1.5}
motion:
  character: [idle_breathe, talk, gesture, walk, react_jump]
  effects: [dust, sparkle, sweat_drop, speed_lines]
text:
  captions: word_pop | karaoke | beat_pill | none
  caption_font: devanagari_bold
  callouts: [label_pill, ruler, arrow, number_counter]
audio:
  narration: true
  voice_casting: {narrator: [adult, warm, energetic], characters: by_personality}
  emotion: expressive
  music_moods: [curious, playful, tense]
  sfx_density: medium
story:
  patterns: [why_question, myth_vs_fact, before_after, unsung_hero]
  hook_formulas: [question, surprising_number, visual_contrast]
formats:
  short: {aspect: "9:16", seconds: [30, 55]}
  long:  {aspect: "16:9", seconds: [180, 480], chapter_s: 45, avg_shot_s: 4.5}
quality:
  style_match_min: 75
  character_consistency_min: 0.8
  max_pictures: 30
```

### 5.3 Database (Alembic migration)
- **`video_templates`** (evolves `content_templates`; the existing rows are migrated as user templates)
  - `id`, `workspace_id`, `channel_id` (null for built-ins), `slug`, `name`, `description`, `tags[]`
  - `engine`, `spec` (JSON), `schema_version`, `version`
  - `is_builtin`, `parent_id` (the template it was copied from), `status` (`active`/`archived`)
  - `preview_video_path`, `preview_frames[]`, `preview_made_at`
  - `est_render_s` (measured, see below), `created_at`, `updated_at`
- **`video_template_revisions`:** `template_id`, `version`, `spec`, `created_at`. Saving a template
  makes a new version; old videos keep pointing at theirs.
- **Episode:** add `template_id`, `template_version`, and `template_snapshot` (the resolved spec plus
  the per-video picks: palette, lighting, seed). This makes re-renders faithful and lets results be
  compared.
- **Channel:** `default_template_id` and `template_mix` (JSON weights for autopilot, e.g.
  `{toon: 0.7, cutaway: 0.3}`).
- **Stats** are read from existing analytics joined on `episode.template_id`: views, retention, drop-off.
  No new table.

Built-ins live as YAML files in the repo (`backend/app/templates/builtin/*.yaml`). At startup they are
upserted by slug and version, so they are reviewed in git like code. They can't be edited in the app;
"Customise" makes a copy.

### 5.4 Backend
```
TemplateRegistry   load built-ins (YAML) + DB templates, validate TemplateSpec, revisions
TemplateResolver   channel → category → template → topic → story; deep merge; only whitelisted fields can be overridden
StyleDirector      per-video picks inside the template's pools; avoids the last N videos' picks (replaces choose_bible's global pool)
CharacterDesigner  grammar → procedural rig parameters, or a reference sheet / sprite set; series lock; fingerprints
PlaceDesigner      plate per place (or per shot); depth map; reuse inside the video; place fingerprint
ShotPlanner        template camera grammar + narration timing; opening-hook rule
Engines            existing renderers + toon_on_plate; read everything from the spec, no hard-coded style strings
TextLayer          word timings → word_pop / karaoke captions; callout layer (labels, rulers, arrows, counters)
AudioDirector      voice casting by spec, emotion tags, music mood pool, SFX density
QualityGate        existing checks + style match + character consistency per template; redraw, then hold for review
PreviewService     per-template sample clip (fixed mini-script, cached); "try with my story" = one scene at draft quality
```
API: `GET/POST/PATCH /api/video-templates`, `POST /api/video-templates/{id}/copy`,
`POST /api/video-templates/{id}/preview`, `GET /api/video-templates/{id}/stats`. Rendering jobs take
`template_id`, or fall back to the channel default.

Autopilot: when a topic is made, choose a template from `template_mix`, weighted by topic fit (an
explainer topic goes to the explainer templates) and later by each template's retention (Phase 10).

### 5.5 UI
- **Templates gallery** (replaces "Formats"/`/templates`): cards with a looping preview, tags (style,
  engine, Short/long), estimated render time, and the number of videos and average retention for the
  template.
- **Template page:** preview, sample frames, "what this template controls" in plain words, recent videos
  made with it. Buttons: **Use as channel default**, **Copy and customise**.
- **Editor** (for copies), in sections: Look, Characters, Places, Camera and motion, Text, Sound, Story,
  Formats. Each section has guided controls (pickers, sliders, chips) and an "advanced" prompt field.
  A **Test render** button makes a 6–8 s draft with a sample script; the last few test frames are shown
  side by side.
- **Choosing a template:** a template picker on Topic, Story and "Make video" (defaults to the channel
  default). The topic page already shows where each setting came from; it will name the template there.
- **Autopilot settings:** a template mix with weights.

---

## 6. Quality, speed, hardware and cost (16 GB Mac mini M4)

Measured so far: FLUX Klein 4B (4-bit) draws a 576×1024 picture in **35–70 s** when the Mac is idle,
and 2–3× slower while Photos analysis runs. One picture worker needs ~6–7 GB, so **only one render with
pictures can run at a time**. With a browser, VS Code and dev servers open, it swaps and renders stall.

Estimates for a 45 s Short:

| Template engine | Pictures per video | Picture time | Total |
|---|---|---|---|
| toon_on_plate | 4–6 plates (characters are procedural) | 3–6 min | **~7–9 min** |
| cinematic (one picture every 2.5 s) | ~18 shots + 2–4 sheets + ~3 redraws | 15–25 min | **~16–25 min** (16–19 min measured) |
| line-art meme | ~10–14 | 8–12 min | ~10–13 min |
| motion graphics | 0 | – | ~2 min |
| Long video, 5 min, toon_on_plate | ~25 plates | ~25 min | ~35–45 min |
| Long video, 5 min, cinematic at 4.5 s per shot | ~70 | ~60–80 min | ~1.5 h (overnight only) |

- **Throughput:** an 8-hour overnight queue makes ~25 cinematic Shorts or ~50 toon Shorts. That's
  enough for several videos a day. Daytime rendering competes with your own apps for memory.
- **Running cost:** pictures, voices (Kokoro offline), music and rendering cost nothing but electricity.
  Gemini text, writing and picture/style checks cost a little per video and are already recorded on the
  Costs page; Phase 1 sets a per-template cap. Cloud hero shots and cloud images are off by default and
  priced per use. Check current provider pricing before turning them on; the per-video budget caps
  already exist.
- **Quality ceiling:** stills with camera and parallax motion, procedural or cutout character motion,
  and mouth movement from voice loudness are achievable locally. Fully animated, consistent characters
  walking through generated scenes are not achievable locally on 16 GB. That is why the first template
  uses procedural characters: they move freely and stay perfectly consistent.
- **If you upgrade:** a 32–64 GB Mac allows larger pictures (768×1344+) and two workers, and makes
  local video models worth re-testing. A rented GPU per batch is the other option.

---

## 7. Phases

Each phase ends with real test renders in a throwaway studio (never the channel's episodes), contact
sheets, and the acceptance checks listed.

**Phase 0: references and baseline (1–2 days)**
- With download approval: frame-by-frame pass on the 9 references: cut rate, shot sizes, caption timing,
  motion types, audio layers. Update section 1 and the template specs with numbers.
- Baseline: render the same 2 scripts with today's storybook and cinematic formats. These are the
  "before" videos.

**Phase 1: template core (3–4 days)**
- `TemplateSpec` v1, YAML built-ins, migration (`video_templates`, revisions, episode snapshot, channel
  default and mix), registry, resolver, API.
- **Fix limit 1:** the renderer reads the resolved template; `StyleDirector` picks inside the template's
  pools; series looks are actually locked.
- Move the hard-coded style strings (cinematic `STYLES`, storybook `STYLE`) into built-in templates.
- Tests: spec validation, merge order, override whitelist, snapshot round-trip, "prompt from spec"
  snapshot tests, migration of existing profiles.
- Acceptance: a video made with template X records X's version, and its prompts contain only X's style.

**Phase 2: Toon explainer on 3D places, end to end (5–7 days)**
- Character grammar → procedural rig generator: head shapes, face sets, outfits, headwear, accessories,
  skin tones, an expression set. At least 30 visibly different characters from one grammar, checked by
  fingerprints.
- Generated "3D render" plates per place, with depth parallax and a soft contact shadow under characters.
- Word timings (Edge boundaries, MLX Whisper for Kokoro) → `word_pop` captions in Devanagari and Latin.
- Callout layer: label pill, ruler, arrow, number counter, driven by script beats.
- Acceptance (6 test videos): style match ≥ 75 on every shot; no character design repeated across the
  6; no static picture over 4 s; first visual change by 1.5 s; loudness −14 ± 2 LUFS; your own review.

**Phase 3: Templates UI and previews (4–5 days)**
- Gallery, template page, copy and customise editor, test render, pickers on topic, story and "make
  video", channel default, autopilot mix.
- Preview clips for every built-in (made once and cached).
- Acceptance: pick, copy, edit, test render and use as default works for a new user without help.

**Phase 4: 3D cutaway explainer (4–5 days)**
- Cutaway place prompts, a clay or low-poly character sheet, step-by-step reveal shots, callouts tied
  to numbers in the script.
- Acceptance: 4 test videos, style match ≥ 75, callouts correct against the script's numbers.

**Phase 5: motion and transitions library (3–4 days)**
- Transitions per template (cut, whip, zoom punch, match), impact camera shake, effect particles (dust,
  speed lines, sweat drop, sparkles), expression changes on beat words, props held by hands.

**Phase 6: audio per template (2–3 days)**
- Voice casting rules from the spec, emotion tags per line, a music mood pool, SFX density; a licensed
  comedy and impact SFX pack with licences recorded.
- Acceptance: music ≥ 12 dB under speech; no narrator voice in 3 unrelated videos in a row.

**Phase 7: more templates (2–4 days each)**
- In order: Object hero cartoon, Line-art meme comedy (no narration, timing to music and SFX),
  Cinematic realistic, Anime, Clay/paper-cut. Each gets a YAML spec, any engine tweaks, a preview and 4
  acceptance renders.

**Phase 8: long-form (4–6 days)**
- Chapters, plate reuse, 16:9 framing (characters re-laid out, not cropped), longer music with sections,
  overnight queue with resume. Toon explainer first.
- Acceptance: a 5-minute video rendered overnight with no stalls; chapter markers in the YouTube
  description.

**Phase 9: learning loop (2–3 days)**
- Per-template retention and drop-off in Analytics; autopilot weights templates by results (a small
  exploration share keeps testing others); flag weak templates.

Roughly 5–7 weeks of work in total, ordered so each phase ships something usable. Phases 1–3 deliver
the first complete template experience.

---

## 8. Testing approach
- **Unit tests:** spec validation, merge order, override whitelist, revision snapshots, style director
  pools and avoidance, the character grammar generator (determinism by seed, variety across seeds),
  word-timing alignment.
- **Snapshot tests:** spec → prompts and spec → render config for every built-in (catches accidental
  style drift).
- **Draft render smoke test:** each engine renders 3 s at draft quality from a fixed script inside the
  test suite (fast, no pictures: a fake image provider).
- **Acceptance renders:** in the throwaway studio, per template, with contact sheets and the quality
  report: style match, character consistency within a video, design distance across videos, motion
  (no picture static over 4 s), hook timing, loudness.
- **Your review:** a short checklist per template (looks like the template, characters readable,
  captions in sync, nothing copied) before it's offered to autopilot.
- **On the channel:** new templates start at a small autopilot weight; compare retention with the
  previous videos before raising it.

---

## 9. Decisions (agreed 16 Dec 2026)
1. **First templates:** Toon explainer on 3D places, then 3D cutaway explainer.
2. **House style:** one or two templates per channel, with variety inside them.
3. **Merge "Content profiles" into "Templates":** existing profiles become user templates.
4. **Cloud spend:** hero shots and cloud images stay off; revisit later.
5. **Still open:** downloading the 9 reference videos for the Phase 0 frame analysis. To be asked when
   Phase 0 starts.

The end-to-end flow (topic → story → script → template → storyboard → render → review → upload →
analytics), template defaults, automatic vs. manual modes and all screen changes are in
[video-templates-ux-flow.md](video-templates-ux-flow.md). Phase 3 above is built as its 3a and 3b.
Series and cast (character bibles, designs per template, locked voices, sets, episode memory) are in
[series-cast-plan.md](series-cast-plan.md); its phases S1–S7 are interleaved with the phases above.
