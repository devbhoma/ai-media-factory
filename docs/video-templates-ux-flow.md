# Video templates: end-to-end flow and UI/UX plan

Status: proposal, 16 Dec 2026, for review before building. Companion to
[video-templates-plan.md](video-templates-plan.md), which covers the engines, data model and phases.

This plan answers four questions:
- How does one video travel from **topic → story → script → template → render → review → upload →
  analytics**?
- Where does the **template** get decided, and by whom?
- What runs **automatically**, and where can a person **step in**?
- Which **screens** change, and how?

---

## 1. Today vs. target

**Today**
- **The format is set in five places:** channel Settings, Topic ("Production preferences"), Story
  ("Production overrides"), Script ("Video format & pipeline settings", a large technical form) and
  per draft. The "Formats" tab is the content profiles page.
- **Autopilot never applies a profile.** Its topics use only channel and category defaults, and the
  renderer picks its own art style anyway.
- **You first see the look when the full render is done.** There's no preview.

**Target**
- **One concept, Template,** picked once as a channel default and changed only where it matters.
- **Every screen shows which template a video uses and why** (for example "from Series: Rail Facts"),
  with one click to change it.
- **Autopilot chooses templates by itself**, from a template mix you control, and learns which ones
  perform.
- **The look is visible before the expensive render:** a template preview, and a storyboard for each
  video (a few cheap pictures).
- **Technical render settings move behind an "Advanced" toggle.** Nobody needs them for normal use.

---

## 2. The pipeline, stage by stage

```
 Sources                Topic        Story        Script        Storyboard      Render        Review        Publish        Learn
(research,   ───▶  ┌────────┐  ┌────────┐  ┌──────────┐  ┌──────────┐  ┌────────┐  ┌────────┐  ┌──────────┐  ┌──────────┐
 series,           │ accept │─▶│ write  │─▶│ draft +  │─▶│ looks +  │─▶│ shots, │─▶│ QC +   │─▶│ upload + │─▶│ analytics│
 catalog,          │        │  │ ideas  │  │ facts    │  │ cast +   │  │ voice, │  │ watch  │  │ schedule │  │ per      │
 manual)           └────────┘  └────────┘  └──────────┘  │ places   │  │ music  │  └────────┘  └──────────┘  │ template │
                        ▲            ▲            ▲      └──────────┘  └────────┘                            └────┬─────┘
                        │      template is        │      template PINNED                                          │
                        │      suggested here     │      at script draft                                          │
                        └──────────────── scores, hooks, template weights flow back ──────────────────────────────┘
```

| Stage | What happens | Where the template matters | Auto when… | Manual touchpoint |
|---|---|---|---|---|
| **Sources** | Trend research, series backlog, evergreen catalog, or you type an idea | – | Autopilot on | "New video" or "New topic" |
| **Topic** | Scored, accepted | **Suggested:** from series, category, channel default, or the autopilot mix (by topic fit) | `auto_accept_topics` and score ≥ minimum | Accept, dismiss; change the template |
| **Story** | Story ideas written using the template's story patterns and hooks | Story patterns, hook formulas, cast size | Score ≥ `auto_approve_min_score` | Approve, edit, override the template |
| **Script** | Narration, scenes, characters, places; fact check | **Pinned here:** the template's version is saved on the script. Caption type, voice casting and shot pacing come from it. | `auto_script`, fact check passes | Edit lines; "Change template" (re-plans visuals, keeps narration) |
| **Storyboard** (new) | The look picked inside the template (palette, lighting), the cast designed, one picture per place, plus a frame per scene at draft quality | All visual rules | Skipped in autopilot unless the gate is on | Approve, "new look", redesign a character, redraw a place |
| **Render** | Shots, motion, voice, music, captions, callouts | Engine plus spec | `auto_produce` | Progress with an estimated time |
| **Review** | Quality report: style match, character consistency, variety vs. recent videos, loudness, facts | Template's quality thresholds | Everything passes and `auto_publish` is on | Watch; redraw a shot; re-render with a new look or another template; approve |
| **Publish** | Upload, thumbnail, schedule into the next slot | – | `auto_publish` | Pick a time or visibility |
| **Learn** | Views and retention per video | Results per template and per story pattern | Always | Analytics → Templates; adjust the mix |

### When the template is decided
- **Suggested** when a topic is created, so story ideas are written for it (a cutaway template gets
  "how it works" stories; a meme template gets punchline stories).
- **Pinned** when the script is drafted. The script stores `template_id`, `template_version` and the
  reasons. From then on, editing the template doesn't change this video, unless you click "Use the
  new version".
- **The look is picked at storyboard time:** palette, lighting and seed, inside the template's pools,
  avoiding recent videos. It's saved in the episode's template snapshot, so a re-render looks the same.
  "New look" picks again.

---

## 3. Choosing the template: one rule everywhere

The most specific explicit choice wins:

```
1. This script         (chosen on the script or storyboard)
2. This story          (story override)
3. This topic          (topic setting, or the template chosen in "New video")
4. Series              (the series' locked template, e.g. "Rail Facts" always uses Toon explainer)
5. Category            (optional default per category, e.g. Science → 3D cutaway)
6. Channel default     (always set; first-run setup picks one)
7. Auto                (only if levels 1–6 say "Auto": the template mix picks by topic fit + results)
```

- Every level can say "Auto". Auto is resolved by the **template mix** (Autopilot settings): weights
  per template, adjusted by topic fit and, later, by retention, with a small exploration share. This
  replaces today's automatic format chooser for templates.
- **The UI always shows the winning level**, for example: `Template: Toon explainer · from Series "Rail
  Facts"` with a "Change" link. Changing it on a page sets that page's level and says what it now
  overrides.
- **Series lock:** overriding a series template on one story asks "Use a different look for this
  episode? The series cast will be redesigned in that style." Defaults to no.
- **Format:** Short or long-form follows the same chain. A template that doesn't support the chosen
  format is shown disabled with the reason ("Short only").

---

## 4. Automatic vs. manual: three working modes

The same switches as today, plus one new gate. They're presented as three presets with a "Custom"
option on the Autopilot page.

| Gate | **Full autopilot** | **Review before publish** (recommended start) | **Hands-on** |
|---|---|---|---|
| Accept topics | auto (score ≥ 75) | auto | you |
| Approve stories | auto (score ≥ 60) | auto | you |
| Draft scripts | auto | auto | you click "Draft" |
| Fact check | `llm` | `llm` | `review` |
| **Review storyboard** (new) | off | off | **on** |
| Render | auto | auto | after storyboard approval |
| Publish | auto into slots | **you approve in Inbox** | you |
| Template | mix (Auto) | mix (Auto) | chosen per video |

Things that always stop for a person, whatever the mode:
- Failed checks after the maximum number of redraws.
- Doubtful facts.
- Kids-safety concerns.
- YouTube or budget problems.
- A required template that can't run (for example, the picture worker is down: "Waiting: picture
  engine offline", with **Use fallback template** and **Retry** buttons).

---

## 5. Screens

### 5.1 Navigation
Same six places; only the tabs change.

```
Inbox · Episodes · Calendar · Analytics · Channel · Account
Episodes tabs: Board · Topics · Stories · Scripts · Videos · Publishing
Channel tabs:  Templates (was Formats) · Series (with Cast library, see series-cast-plan.md) · Autopilot · Categories · Settings
```
Templates becomes the first Channel tab. There's also a global **+ New video** button at the top of
the sidebar.

### 5.2 First-run setup (new channel or empty template choice)
A five-step wizard, which can be reopened from Settings:
1. **Channel:** name, language, audience (as today).
2. **House style:** a template gallery with previews. Pick 1–2 house templates (recommended: Toon
   explainer on 3D places for Hindi explainers). The first one becomes the channel default.
3. **Cast:** optional. Create a series and its cast, designed in the house template's style.
4. **How automatic:** the three modes above.
5. **Connect YouTube** and the publish slots.

If the wizard is skipped, the channel default is the built-in **Toon explainer on 3D places** and the
mode is **Review before publish**.

### 5.3 + New video (manual path, one flow)
```
┌ New video ───────────────────────────────────────────────────────────────┐
│ 1 Idea      [ Why are Indian railway tracks different widths?        ]   │
│             or  pick an accepted topic ▾      or  "Give me 5 ideas"       │
│ 2 Template  (●) Toon explainer on 3D places   · channel default  [Change] │
│             ▸ preview loops here                                         │
│ 3 Format    (●) Short 9:16 · 30–55 s   ( ) Long 16:9 · 3–8 min           │
│ 4 Options   Language Hindi ▾   Series: none ▾   Voice: auto ▾            │
│ 5 Then      (●) Stop at storyboard for my review                         │
│             ( ) Go all the way, stop before publishing                    │
│                                                    [ Create story ideas ]│
└──────────────────────────────────────────────────────────────────────────┘
```
This creates a topic (template set at the topic level) and story ideas. You pick one, and the pipeline
continues with the gates chosen in step 5.

### 5.4 Templates gallery (Channel → Templates)
```
┌ Templates ─────────────────────────────── [ + New from scratch ] ┐
│ Filters: Style ▾  Format ▾  Speed ▾  Mine / Built-in              │
│ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐               │
│ │ ▶ preview    │ │ ▶ preview    │ │ ▶ preview    │               │
│ │ Toon explainer│ │ 3D cutaway   │ │ Object hero  │               │
│ │ ★ Default    │ │ In mix 30%   │ │ Built-in     │               │
│ │ Short·Long   │ │ Short        │ │ Short        │               │
│ │ ~8 min/Short │ │ ~18 min      │ │ ~14 min      │               │
│ │ 23 videos ·  │ │ 6 videos ·   │ │ –            │               │
│ │ 41% retention│ │ 38%          │ │              │               │
│ └──────────────┘ └──────────────┘ └──────────────┘               │
└───────────────────────────────────────────────────────────────────┘
```
- **Card actions:** Open, Set as default, Add to mix, Copy and customise, Archive (yours only).
- **Built-ins** show a lock badge and can be copied but not edited.

### 5.5 Template page and editor
- **Overview:** a looping preview, 6 sample frames, "This template decides…" in plain words, recent
  videos made with it and their results, usage (default for the channel, used by 2 series and
  1 category).
- **Editor** (your copies), with a sticky **Test render** panel on the right:
  - Look: art style, palettes, lighting, line
  - Characters: design grammar chips, expressions, diversity
  - Places: source, style, parallax, cutaways
  - Camera and motion: shot mix sliders, shot length, moves, transitions
  - Text: caption type (shown live), font, callouts
  - Sound: voice casting, emotion, music moods, effects density
  - Story: patterns, hooks
  - Formats: Short and long settings
  - Quality: thresholds
- **Test render:** a 6–8 s draft from a sample script, or "Use one of my scripts"; about 1–3 minutes.
  The last 4 test results are shown side by side to compare edits.
- **Saving** creates a new version: "3 scripts use version 2. Update them?" (defaults to no).

### 5.6 Topic page
- "Production preferences" becomes a **Template** card: a chip and the source, Change, and "Customise
  for this topic" (only the fields a template allows overriding: length, music mood, captions on or
  off, voice).
- "Effective settings" keeps its per-field source list, now with "template" as a source.

### 5.7 Story page
- A template chip in the header. "Production overrides" moves under the template card.
- The Characters section says "Designed in *Toon explainer* style when the storyboard is made."
  Series cast shows their locked designs.

### 5.8 Script page (largest change)
```
┌ Script: Why tracks are different widths ─────────── [Approve & make storyboard] ┐
│ Template  Toon explainer on 3D places v3 · from Channel default   [Change] [⋯]   │
│           Short 9:16 · ~45 s · Hindi · narrator: auto · captions: word pop        │
│ ───────────────────────────────────────────────────────────────────────────────  │
│ Scenes (narration, who is in it, where, beats)      ← unchanged editor            │
│ ...                                                                              │
│ ▸ Advanced render settings (old "Video format & pipeline settings", collapsed)   │
└──────────────────────────────────────────────────────────────────────────────────┘
```
- **Change template:** pick another one. Narration is kept; scene visuals, shot pacing and callouts are
  re-planned. "Also rewrite for this template's story style" is an option.
- The approve button follows the mode: "Approve & make storyboard" (hands-on) or "Approve & render".

### 5.9 Storyboard (new tab on the episode or video page)
```
┌ Storyboard ─ Toon explainer · look: monsoon greys, soft daylight ── [New look] ┐
│ Cast:   [Ravi ✎] [Meera ✎] [Station master ✎]       ← designs, redesign each      │
│ Places: [Old station ↻] [Track yard ↻] [Map room ↻] ← plates, redraw each         │
│ Scenes: 1 ▣ 2 ▣ 3 ▣ 4 ▣ 5 ▣ 6 ▣                       ← one draft frame + caption   │
│ Estimated render: ~6 min                       [ Approve & render ] [ Back to script ] │
└──────────────────────────────────────────────────────────────────────────────────┘
```
- **Cost:** roughly 2–4 minutes, since it makes only the cast, the places and one frame per scene.
  Those pictures are reused by the render, so nothing is wasted.
- **Autopilot:** makes the storyboard silently as the render's first step. With the storyboard gate on,
  it waits in the Inbox.

### 5.10 Video page (after render)
- Player, plus a **quality report grouped by template criteria:** style match per shot (a strip of
  thumbnails, low scores in red), character consistency, variety vs. the last 5 videos, hook timing,
  loudness, facts.
- **Fix actions, cheapest first:**
  - Redraw a shot
  - Re-voice a line
  - New look (same template)
  - Re-render with another template (script kept)
  - Back to script
- **Approve for upload.** Then Publishing works as today: title, description and tags; the template is
  saved as internal metadata, never in the YouTube text.

### 5.11 Episodes board
Columns: Topic · Story · Script · **Storyboard** · Rendering · Review · Scheduled · Published.
- **Each card shows:** a thumbnail (storyboard frame or render), the template chip, the format badge
  (Short/Long) and the gate it's waiting on.
- **Filters:** template, series, format, "needs me".

### 5.12 Inbox (new item types)
| Item | Actions |
|---|---|
| Storyboard to review (hands-on mode) | Approve & render · New look · Open |
| Style check failed after redraws | Accept anyway · Redraw · Other template |
| Template can't run (engine offline or a model missing) | Use fallback template · Retry |
| Test render ready | Open template |
| Template update available for queued scripts | Update · Keep |

### 5.13 Series & cast, Categories, Autopilot, Analytics
- **Series:** a locked template and an optional locked look (palette, lighting). The cast is designed in
  that template's style. Changing the series template offers "Redesign cast" (with a side-by-side
  comparison).
- **Categories:** optional default template per category.
- **Autopilot:**
  - the mode presets;
  - a **template mix** (weights, a "learn from results" toggle, an exploration share);
  - a **long-form share** (e.g. 1 long video a week);
  - render time windows (e.g. picture renders only 00:00–07:00, because of the Mac's memory).
- **Analytics → Templates:** views, average retention, drop-off second and published count per
  template and per story pattern; suggestions such as "Toon explainer keeps 9% more viewers than 3D
  cutaway on Science topics: raise its weight?"

---

## 6. Status, progress and messages
- **Realtime progress uses template words:** "Designing characters 2/3", "Painting places 3/5", "Shots
  12/18", "Voices", "Music", "Checking style". It shows an **estimated time** from each template's
  measured render times.
- **One status vocabulary everywhere:** Waiting for you · Queued · Working · Needs fix · Ready ·
  Scheduled · Published.
- **Every automatic decision has a "why":** template source, look picked ("avoided the last 4 videos'
  palettes"), voice cast, music.

---

## 7. Edge cases
| Case | Behaviour |
|---|---|
| Template archived while scripts use it | They keep their pinned version; new work uses the next level of the chain |
| Template needs pictures and the picture engine is offline or busy | Queue with the reason; after a timeout, use the template's `fallback_template` (if set), else wait in the Inbox |
| Template doesn't support long-form | Disabled in pickers with "Short only"; autopilot skips it for long videos |
| Language vs. captions | Hindi uses the Devanagari caption font automatically; a template can't force Latin captions on Hindi |
| Series cast in a new template | A one-time "Redesign cast" with a before/after comparison; old episodes are not changed |
| Budget or time limit reached | The render stops at the storyboard stage with the reason; nothing is half-published |
| Edited template version | Queued scripts keep their version unless you choose "Update" |

---

## 8. Backend additions needed for this UX
(On top of [video-templates-plan.md](video-templates-plan.md) section 5.)
- `GET /api/video-templates/resolve?topic_id|story_id|script_id`: the winning template, its level and
  the full chain (for the "from …" chips).
- `PUT /api/{topics|stories|scripts}/{id}/template`: set or clear the override at that level.
- `POST /api/scripts/{id}/storyboard` and `GET …/storyboard`: make or read the storyboard; items can be
  redone (`new_look`, `redesign_character`, `redraw_place`).
- `POST /api/episodes/{id}/rerender`: `{template_id?, new_look?, shots?: [...]}`.
- Template mix, long-form share and render windows in `ChannelAutomation`; `default_template_id` on
  the channel; `template_id` on series and categories.
- A new `storyboard` status between script approval and render; an Inbox provider for the new item
  types.
- Realtime events: `storyboard.progress`, `render.progress` with template activity words and an
  estimated time.
- Migration: content profiles become user templates; topics' `template_id` points to them; the channel
  default is set from the current `default_video_type` (2D → Toon explainer, etc.).

---

## 9. Build order for the UX
These slot into Phase 3 of the main plan, split in two so each half ships something usable.

**3a: picking and showing templates (4–5 days)**
- Templates gallery, template page, copy and customise editor, test render.
- The resolution chain with "from …" chips on Topic, Story and Script; the Template card replacing
  the old preference and format blocks; Advanced collapsed.
- First-run wizard; the channel default; series and category templates.
- Acceptance: on a fresh channel, a person can choose a house template, make a video from "+ New
  video" and see why that template was used, without opening Advanced.

**3b: storyboard, autopilot mix and learning (4–5 days)**
- Storyboard tab, gate and Inbox items; storyboard pictures reused by the render.
- Board columns, cards and filters; video page fix actions; re-render with another template.
- Autopilot mode presets, template mix, long-form share, render windows.
- Analytics → Templates (filled once enough videos exist).
- Acceptance: autopilot makes 3 videos overnight from the mix with no manual step, each with its
  template and look recorded. In hands-on mode, a video stops at the storyboard and goes through after
  approval.

Testing for both: component tests for the pickers and the chain display; API tests for resolution
order, pinning, version updates, storyboard reuse; one end-to-end click-through per mode in the
throwaway studio (with a fake picture engine for speed, then once with the real one).
