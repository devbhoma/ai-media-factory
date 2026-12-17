# Series and cast: expansion plan

Status: proposal, 16 Dec 2026, for review before building. Fits into
[video-templates-plan.md](video-templates-plan.md) (engines, templates) and
[video-templates-ux-flow.md](video-templates-ux-flow.md) (topic → story → script → template → storyboard →
render → publish).

Goal: a series should feel like a real show. A small cast that viewers recognise, with:
- fixed designs, voices and personalities;
- relationships, running gags and memory of earlier episodes;
- recurring places and a familiar episode structure.

At the same time, every episode tells a new story, and characters stay consistent in every template
they're drawn in.

---

## 1. What exists today

**Series** (`models/entities.py`, `modules/series/service.py`, `components/series.tsx`)
- **Fields:** name, pillar, premise, lesson focus, audience, language, content nature, seed keywords,
  status, and `cast_ids` (a JSON list, at most 6 characters).
- **Can do:**
  - generate series ideas (`suggest_series`);
  - generate topics inside a series (`generate_topics`);
  - make a long-form compilation of finished Shorts.
- **Story writing:** receives the series and its cast, avoids recent conflict-and-resolution shapes, and
  "may refer back" to earlier episodes.

**Cast** (`Character` with `is_cast = true`)
- **Fields:** name, kind, role, personality, description, a body type (`rig_type`, about 10 drawn rigs),
  7 look fields (costume, skin, outfit, accent, hair style, hair colour, accessory), a voice profile
  (gender and age only).
- **Pictures:** one reference picture, and a sprite set of about 14 painted poses (needs a picture model).
- **Lock:** `lock_cast` copies the cast's look onto script characters whose name matches exactly.

### Limits

| # | Limit | Where | Effect |
|---|---|---|---|
| 1 | **Voices aren't locked.** Only gender and age are stored; the voice is picked fresh each video (least-used voice). `Character.voice_id` exists but is never set. | `voice_generation/casting.py`, `series/service.py` | A character can sound different in each episode |
| 2 | **The lock matches by exact name.** "Ravi" is locked; "Ravi bhaiya" or "रवि" is not. | `lock_cast` | The cast silently turns into a new character |
| 3 | **One design per character,** not per template. A rig plus one reference picture. | `Character` | Switching template means the character looks off-style or changes |
| 4 | **Personality is one text field.** No speech style, catchphrases, likes, fears, quirks, growth. | | Dialogue sounds generic; characters feel interchangeable |
| 5 | **No relationships** (siblings, rivals, mentor). | | No dynamics between characters across episodes |
| 6 | **No memory between episodes.** Nothing records what happened, which facts were established, or running gags. | | Episodes contradict each other; no callbacks |
| 7 | **No recurring places.** Each episode invents its places. | | The show has no "home" |
| 8 | **No episode format:** no cold open, intro sting, sign-off line, theme music, title format, thumbnail style. | | Episodes don't feel like one show |
| 9 | **Flat cast list, at most 6,** shared by the channel; no guest characters, no way to make a guest recurring. | `cast_ids`, `MAX_CAST` | Hard to grow a world |
| 10 | **No results per character or series.** | analytics | Can't tell who viewers come back for |

---

## 2. Concepts

```
Series ──has──▶ Series bible (premise, world rules, tone, lesson focus, episode format, look, theme music)
   │                │
   │                ├─▶ Sets (recurring places, one plate per template)
   │                └─▶ Template (locked) + look (palette, lighting)
   │
   ├──cast──▶ Character (who they are: bible, relationships, voice; channel-wide, can be in several series)
   │              ├─▶ Design per template (rig settings, or model sheet + expressions + poses)
   │              ├─▶ Voice lock (per language: provider, voice, pitch, style)
   │              └─▶ Wardrobe variants (default, festive, rain, night, school…)
   │
   ├──episodes──▶ Episode log (what happened, who appeared, facts set, gags, open threads)
   └──guests───▶ Guest characters (per episode, designed in the template; can be promoted to recurring)
```

**Identity vs. design.** A character's identity (name, personality, voice, relationships, history)
belongs to the character. Their design belongs to a pair: character + template. Ravi has one identity,
plus a toon design for "Toon explainer" and a clay design for "3D cutaway". Both are derived from the
same description and colours, so he's recognisable in either.

---

## 3. What each piece holds

### 3.1 Character bible
- **Identity:** name, names in other scripts (e.g. "रवि"), allowed name variants ("Ravi bhaiya"), age,
  kind (human, animal, robot, object, fantasy), role in the show (lead, sidekick, mentor, rival, comic
  relief).
- **Personality:**
  - 3–5 traits;
  - a want and a fear;
  - a quirk;
  - likes and dislikes;
  - a growth direction (e.g. "learns patience").
- **Speech:**
  - speaking style (short sentences, asks questions, formal Hindi, Hinglish);
  - 1–3 catchphrases, used sparingly;
  - words they never say.
- **Look (template-neutral):** body shape, colours, hair, outfit, signature accessory, signature prop.
  Every template design follows these.
- **Wardrobe variants:** default plus optional festive, rain, winter, night and school outfits, picked by
  the story's setting.
- **Safety and originality:**
  - names and descriptions are checked against the blocked-terms and franchise lists;
  - an extra "resembles a known character?" check at creation;
  - no real people.

### 3.2 Design per template (`character_designs`)
- **Procedural templates** (Toon explainer): locked rig settings (head shape, face set, outfit, headwear,
  accessory, colours), derived once from the bible. Deterministic, so the character is identical in
  every frame and every episode.
- **Picture templates** (cutaway, cinematic, anime…):
  - a **model sheet** (front, three-quarter, side);
  - an **expression sheet** (6–8 expressions);
  - a **pose set** (the existing ~14 sprite poses).
  All drawn with the model sheet as reference.
- **Fingerprints:** each design gets one (outline hash and colours, as in `diversity.py`). Every shot is
  checked against it, and new guests must be different from it.
- **Status:** draft → approved (locked). Only approved designs are used by autopilot.

### 3.3 Voice lock (`character_voices`)
- Per language: provider, voice, pitch, style, plus a fallback voice when the provider is offline (e.g.
  Edge down → a Kokoro voice of the same gender and age).
- Set by an **audition**: the same 2 lines read by 3–4 fitting voices; you pick one, or autopilot picks
  the best fit and locks it.
- **Casting rules:**
  - cast voices are never given to anyone else in the same video;
  - narrator rotation skips cast voices;
  - the series narrator can also be locked.

### 3.4 Relationships
- Pairs with a type (siblings, friends, rivals, mentor–student, neighbours, pet–owner) and one line of
  dynamics ("Meera teases Ravi but always helps him"). The story writer receives them for the
  characters in the episode.

### 3.5 Series bible (extends `Series`)
- **Already there:** premise, pillar, lesson focus, audience, language.
- **New world fields:** world rules ("set in a small Rajasthan railway town; no magic"), tone (gentle,
  comic, adventurous), things never to do.
- **Template and look:** the locked template and optional locked palette and lighting (from the UX
  plan).
- **Episode format:** cold open (hook within 1.5 s), optional 1–2 s intro sting, beats, sign-off line or
  catchphrase, end card. Different for Shorts and long videos.
- **Theme music:** a series motif (generated once and locked), used in the sting and sign-off, plus an
  episode track in the same key and mood.
- **Packaging:** title format (e.g. "{hook} | Rail Facts #12"), thumbnail style, YouTube playlist.
- **Seasons and arcs:** optional. A season goal ("Ravi trains for the science fair") spread over N
  episodes, with arc beats placed on given episodes.
- **Cadence:** episodes per week (for the autopilot mix).

### 3.6 Sets (recurring places)
- **Fields:** name, description, which characters are usually there, and a plate per template (painted
  once, reused in every episode).
- **Variants:** day, night, rain, festival, made from the same plate as a reference so it stays the same
  place.
- **How scripts use them:** the story writer gets the set list and is asked to use 1–2 home sets plus at
  most one new place per episode. New places that recur can be saved as sets.

### 3.7 Episode log (continuity memory)
- Written automatically after a script is approved, and confirmed when the episode is published. A cheap
  model pass extracts:
  - who appeared;
  - what happened (2 lines);
  - **facts set** ("Meera has a cat named Bijli", "Ravi is scared of heights");
  - **running gags**;
  - **open threads** ("Ravi promised to fix the clock").
- **Story writing** receives the series log digest:
  - the last 5 episodes' summaries;
  - all facts set;
  - open threads;
  - gags with when they were last used (so they aren't overused).
- **Continuity check:** before approval, the script is checked against the facts. A contradiction is a
  warning, with the fact and the line.
- You can edit, pin or delete log entries ("this never happened").

### 3.8 Guests and growing the cast
- Each episode can have 0–2 guest characters, designed in the template's style and checked to look
  different from the cast and recent guests.
- After a guest appears, the system can suggest promoting them ("Bijli the cat appeared in 3 episodes,
  and those kept 8% more viewers. Make her recurring?"). Promoting saves the design and voice locks.
- **Cast limits:** up to 6 core members per series (as today), plus a recurring-guest pool of up to 10.
  Characters can belong to several series (crossovers).

---

## 4. How it connects to the pipeline

| Stage | What the series and cast add |
|---|---|
| **Topic** | Series topics come from the premise, lesson focus, open threads, arc beats due and seed keywords; the topic is tagged with the series |
| **Story** | The writer receives the bible, the episode format, the cast bibles **for the characters chosen for this episode** (2–4, rotated so everyone gets lead episodes), relationships, sets, the log digest and avoid-lists. Output: cast list with roles in this episode, the set(s) used, a callback to an earlier episode (optional), the arc beat if one is due |
| **Script** | Dialogue in each character's speech style; catchphrase at most once; sign-off line from the format. **Locked by character ID**, not by name: the writer returns `cast_id`; name variants and other scripts are matched as a fallback. Continuity check |
| **Template** | The series' locked template; the designs for that template must be approved (if missing: "Design cast for this template" runs first) |
| **Storyboard** | Uses approved designs and set plates (no new drawing for them); guests and new places are drawn; wardrobe variant picked by setting |
| **Render** | Rig settings or sprites from the designs, locked voices, intro sting and theme motif, title card with episode number |
| **Review** | Each shot's characters are checked against their design fingerprint; voice is the locked voice; continuity warnings |
| **Publish** | Title format with episode number, series playlist, description line "Episode N of {series}"; compilation of N episodes (exists) |
| **After publish** | Episode log confirmed; analytics per character and set; promotion suggestions |

---

## 5. Data model (Alembic migration)

| Table / change | Columns |
|---|---|
| `characters` (extend) | `name_variants[]`, `age`, `traits[]`, `want`, `fear`, `quirk`, `likes[]`, `dislikes[]`, `growth`, `speech_style`, `catchphrases[]`, `never_says[]`, `look` (template-neutral JSON), `signature_prop`, `wardrobe` (JSON variants), `status` (`draft`/`active`/`retired`); keep existing columns for migration |
| `character_designs` (new) | `character_id`, `template_id`, `template_version`, `kind` (`rig`/`sheet`), `rig_params` JSON, `model_sheet_path`, `expressions` JSON, `poses` JSON, `fingerprint` JSON, `status` (`draft`/`approved`), `created_at` |
| `character_voices` (new) | `character_id`, `language`, `provider`, `voice`, `pitch`, `style`, `fallback_provider`, `fallback_voice`, `locked_at` |
| `character_relationships` (new) | `a_id`, `b_id`, `type`, `dynamic` (text) |
| `series_cast` (new, replaces `cast_ids`) | `series_id`, `character_id`, `membership` (`core`/`recurring_guest`), `role_in_series`, `sort_order` |
| `series` (extend) | `world_rules`, `tone`, `never_do[]`, `template_id`, `look_lock` JSON, `episode_format` JSON, `theme_music_path`, `title_format`, `thumbnail_style`, `playlist_id`, `cadence_per_week`, `season` JSON (goal, arc beats) |
| `series_sets` (new) | `series_id`, `name`, `description`, `usual_cast[]`, `plates` JSON (template → path, variants), `fingerprint` |
| `series_log` (new) | `series_id`, `episode_id`, `kind` (`summary`/`fact`/`gag`/`thread`), `text`, `characters[]`, `status` (`open`/`closed`/`pinned`/`removed`), `last_used_episode_id`, `created_at` |
| `episodes` (extend) | `series_id`, `episode_number`, `cast_in_episode[]`, `guests[]` |

Migration: `cast_ids` → `series_cast` (core); current `rig_type` and look fields → `look` and a Toon
explainer rig design (approved); current reference pictures and sprite sets → sheet designs for the
picture template they were drawn in; `voice_profile` → a voice lock chosen once by the current casting
logic, so each character keeps whatever voice it would get now, then stays fixed.

---

## 6. Generation flows

**New series (wizard, AI-assisted)**
1. Idea, or "suggest" (exists, extended): premise, audience, tone, world rules, lesson focus.
2. Cast proposal: 3–5 characters with full bibles and relationships. Edit, regenerate one, or add your
   own.
3. Template: pick the series template (default: the channel default). Designs are drawn, side by side
   per character; redesign until each one is right, then approve.
4. Voices: auditions, then lock.
5. World: 2–4 home sets proposed and painted; approve.
6. Format: cold open, sting, sign-off, theme motif (generated, with a listen-and-regenerate option),
   title format.
7. First episodes: 6–10 topic ideas from the bible. Accept some, then autopilot continues.

**Add a character to an existing series:** the same bible → design → voice steps, with a "fits with the
cast?" check: different silhouette and colours, a different role, no duplicate personality.

**Switch the series template:** designs for the new template are made from each bible, shown before and
after, and approved one by one. Old episodes are untouched.

---

## 7. UI/UX

Navigation: Channel → **Series & cast** becomes **Series**, with a **Cast library** sub-page.

**Series list:** cards with the key art (cast lineup on the home set), template chip, episode count, next
episode, cadence, retention.

**Series page tabs**
- **Overview:** the bible (premise, world rules, tone, lesson focus, never-do), the season and arc
  progress bar.
- **Cast:** core and recurring-guest lineup. Each card shows the design in the series template, a voice
  play button, role and "last appeared". Actions: add, retire, reorder, promote a guest.
- **World:** sets with their plates and variants; add a set, or redraw a variant.
- **Format:** episode structure, sting and theme player, sign-off, title format, thumbnail style,
  playlist.
- **Episodes:** a timeline with episode numbers, who appeared, log entries (facts, gags, open threads)
  as editable chips, and continuity warnings.
- **Results:** retention per episode, per character (screen time vs. retention), per set; promotion
  suggestions.

**Character page** (from the Cast library or a series)
- Profile (the bible).
- Designs: one tab per template, with model sheet, expressions, poses, Redesign and Approve.
- Voice: audition, lock, fallback.
- Relationships: a small graph with editable lines.
- Wardrobe variants.
- Appearances: episodes and the role in each.
- Results.

**In the pipeline pages**
- **Topic and Story:** series chip; "In this episode": cast chips with roles; "Callback" and "Open
  thread" hints from the log.
- **Script:** speaker names link to the character; a warning when a line contradicts a fact; the
  catchphrase count.
- **Storyboard:** locked designs marked with a lock badge (no redraw unless you unlock); guests and new
  places drawable; wardrobe variant shown.
- **Inbox:**
  - "Design cast for template X" (designs missing);
  - "Voice audition ready";
  - "Continuity warning";
  - "Promote guest?".

**Autopilot:** per-series cadence, series vs. one-off share, and "auto-approve designs and voices for
guests" (on) vs. "for core cast" (always manual, recommended).

---

## 8. Quality checks and acceptance
- **Consistency:** across 5 episodes of one series, every shot's characters match their design
  fingerprint (procedural: exact; picture: above the consistency limit), and each character's voice is
  the same voice ID in every episode.
- **Name robustness:** scripts that use variants ("Ravi bhaiya", "रवि") still lock to the cast; tests
  cover Hindi and English variants.
- **Continuity:** a seeded contradiction ("Meera has a dog" when the log says cat) is flagged; open
  threads get used or closed within N episodes.
- **Variety inside the show:** stories don't repeat conflict shapes (exists), each core member leads at
  least one episode in 5, catchphrases appear at most once per episode, gags aren't reused within 3
  episodes.
- **Guests:** never closer than the similarity limit to the cast or the last 10 guests.
- **Your review:** a series checklist (cast distinct and likeable, voices fit, world recognisable,
  format consistent) before autopilot gets the series.

---

## 9. Phases
These slot into the template phases so nothing is built twice.

| Phase | Work | Days | Slots into |
|---|---|---|---|
| **S1: fix the basics** | Voice lock (table, auditions as a simple pick, casting honours locks, fallbacks); lock by cast ID with name variants; migration of current cast | 3–4 | alongside template Phase 1 |
| **S2: character bible and relationships** | Extended fields, relationships, writer prompts use them, speech style in dialogue, originality check | 3–4 | after Phase 1 |
| **S3: designs per template** | `character_designs`, rig designs for Toon explainer, sheet designs for picture templates, fingerprints, approval, "design cast for template" | 4–5 | with template Phase 2 |
| **S4: series bible, sets and format** | World fields, sets with plates and variants, episode format, sting and theme motif, title format, playlist | 4–5 | after Phase 2 |
| **S5: episode log and continuity** | Log extraction, digest for writing, continuity check, editing UI | 3–4 | after S4 |
| **S6: UI** | Series pages, Cast library, Character page, wizard, Inbox items, pipeline chips | 6–8 | with UX phases 3a/3b |
| **S7: guests, arcs and results** | Guest rules and promotion, seasons and arcs, per-character and per-set analytics, autopilot cadence | 3–4 | with Phase 9 (learning loop) |

About 4–5 weeks in total, interleaved with the template work. S1 fixes visible problems today (voices
changing between episodes, broken name locks), so it can ship first.

---

## 10. Decisions for you
1. **Ship S1 first?** It fixes today's voice and name-lock problems on its own. (Recommended.)
2. **Cast size:** keep 6 core members per series, plus up to 10 recurring guests? (Recommended.)
3. **Shared characters:** allow a character in several series (crossovers)? (Recommended: yes, off by
   default per series.)
4. **Approvals:** core cast designs and voices always need your approval; guests auto-approved?
   (Recommended.)
5. **Continuity strictness:** contradictions block auto-publish, or only warn? (Recommended: block, since
   viewers of a series notice.)
