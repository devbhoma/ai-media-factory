# Content quality plan (Dec 2026)

Branch: `feature/content-quality`. Every phase: analyze → plan → implement → test → validate → review → finalize.
A box is ticked only after its test or check has passed. Status after each phase is recorded at the bottom.

## Findings that started this (13 Dec 2026)
- No views or retention saved for any of the 11 published videos.
- Published frames: one character in one pose, unknown objects drawn as labelled boxes (English labels in Hindi
  videos), a car floating over a river, 6–10 s per shot.
- A published title names a franchise character ("पिकाचु"), on a made-for-kids channel.
- Topics come from gaming/news trends and seed keywords that don't fit a kids channel.
- Every story invents a new cast; the story writer doesn't know what the renderer can draw.
- Stories use the lightest model and grade themselves; one giant prompt writes both the Hindi lines and the scene data.
- 14 menu items; one video crosses 5 pages.

## Phase 1: View data
Root cause: `RUN_JOBS_INLINE=true` and no `make beat`, so no scheduled job (analytics 20:00, research 06:00,
autopilot, sweeper) has ever run. Also, analytics windows wait 24 h + 48 h lag, so there's no early signal at all.
- [x] 1.1 In-process scheduler for single-process mode (runs the same beat table; cross-process lock so reloads or
      two API processes never run a job twice; off when Celery beat is used).
- [x] 1.2 Early stats from the YouTube Data API (views, likes, comments; real time, 1 unit per 50 videos),
      refreshed in place, alongside the settled Analytics windows.
- [x] 1.3 Analytics page shows early stats and when data was last collected; manual "collect now" reports errors.
- [x] 1.4 Tests: scheduler due/lock logic, early stats upsert, collection error paths. Real collection run on the
      user's channel.

## Phase 2: Scene fixes
- [x] 2.1 Unknown objects: never a labelled box. Map common words to a drawable kind (synonyms, Hindi included);
      otherwise draw a neutral icon-like silhouette with no text.
- [x] 2.2 No on-picture text in the wrong language (labels, prop text); subtitles stay in the script language.
- [x] 2.3 Placement rules: land vehicles on ground, boats on water, aircraft in the sky; riders inside vehicles;
      characters not standing in water.
- [x] 2.4 Pacing: split each scene into shots of ~2–3 s (wide / medium / close-up / reaction) by camera, keeping
      audio timing exact.
- [x] 2.5 Tests + render of a real script; contact-sheet check before/after.

## Phase 3: Series and a fixed cast
- [x] 3.1 `series` table: name, pillar, premise, lesson focus, audience, cast (character ids), language, active.
- [x] 3.2 Character bible: locked look (rig, colours, outfit, accessory), voice, personality; reused in stories,
      scripts, renders and image references.
- [x] 3.3 Topic generation inside series (evergreen ideas + Hindi search suggestions instead of trends for kids
      channels); seed keywords per series.
- [x] 3.4 Safety check on topics/stories/titles: brand and franchise names, kid-safety rules (made-for-kids channels).
- [x] 3.5 Starter series for the kids channel created from the UI, not hardcoded.
- [x] 3.6 Tests: isolation per workspace, CRUD, topic generation, safety check.

## Phase 4: Better writing
- [x] 4.1 Story writer gets the series, cast and the list of drawable places/objects/poses.
- [x] 4.2 Separate story model setting (stronger) from the structured-JSON model.
- [x] 4.3 Ranking pass with a fixed checklist (hook ≤2 s, ≤2 places, one lesson, kid-safe, drawable) replacing
      self-graded engagement.
- [x] 4.4 Two-step script: writer (lines + dialogue) then director (scene data from those exact lines).
- [x] 4.5 Language check: no mixed Hindi/Latin words in Hindi titles and lines (repair pass, then reject).
- [x] 4.6 Tests with recorded model responses + one real generation per step.

## Phase 5: Storybook visuals
- [x] 5.1 Character reference image per cast member (generated once, stored, reused).
- [x] 5.2 Scene images generated with the character references for consistency.
- [x] 5.3 Storybook engine: multi-shot camera moves + parallax over each scene picture.
- [x] 5.4 Reliable image provider handling (clear status when quota is exhausted, no silent fallback to text cards).
- [x] 5.5 Storyboard preview (per-shot thumbnail + lines) before full render.
- [x] 5.6 Tests + real render.

## Phase 6: Simpler app
- [x] 6.1 Episodes board (topic → story → script → video → published) with one episode page and stage tabs.
- [x] 6.2 Channel page with tabs (series & cast, autopilot, formats, categories, settings).
- [x] 6.3 Navigation reduced to Inbox, Episodes, Calendar, Analytics, Channel, Account; old URLs redirect.
- [x] 6.4 Inbox usable on a phone.
- [x] 6.5 Build + browser check of every page, desktop and phone width.

## Final
- [x] Full test suite (234 passed), frontend production build, end-to-end run (series → topics → stories → two-step script → storyboard → storybook render with voice) with real AI/image/voice calls on a copy of the real database.
- [x] Report: results, tests, remaining limits.

## Status log
- **Phase 1 done (13 Dec).** Root causes: (a) no scheduler in single-process mode, (b) YouTube Analytics API disabled in
  the user's Google Cloud project (403 accessNotConfigured), previously swallowed per video. Fixes: in-process scheduler
  (verified: API start registered 6 jobs), live counters (verified on the real channel: 11 videos, 9,509 views),
  one clear `analytics_setup` alert that resolves itself (verified on the real channel), analytics page status line.
  Morning research now runs only for autopilot channels (autopilot already researches first). Tests: 12 new; full suite 140+ passed.
  Needs the user: enable "YouTube Analytics API" in Google Cloud for retention data.
- **Phase 2 done (13 Dec).** Also found: 15 listed object kinds (desk, bag, key, ball, box…) had no drawing and showed
  as a yellow dot; all now drawn, fallback removed. Unknown objects/creatures go to `scene.undrawn` (shown later in the
  storyboard). Labels that name a different vehicle win over the written kind (the "trade boat" written as a car).
  Shots: wide → medium → close/reaction every ~2.6 s, cut on speaker changes; each shot drawn at a resolution matched
  to its zoom, so close-ups are sharp with no added render time (cosmic-villain video: 81 s for 48 s before and after).
  Verified by re-rendering two published videos (contact sheets). Tests: 60 new; full suite 202 passed.
  Not changed: scenes with a moving vehicle keep one camera that follows it.
- **Phase 3 done (13 Dec).** Series + character bible (cast look/voice locked: scripts can't change it, the render
  never re-infers it, the script sync never overwrites it). Topics generated inside a series with YouTube search phrases;
  autopilot uses series topics instead of trend research while a series is active (`topic_source`). Safety: franchise
  list now in English + Hindi (the "पिकाचु" title is caught), per-channel blocked terms, kids-safety terms for
  made-for-kids channels; applied to topics, cast, series, stories (blocks approval) and video QC. Starter series come
  from "Suggest series" in the UI, not from code. Verified with real model calls on a copy of the real database:
  3 original kids series with casts (5.3 s), 6 on-premise Hindi topics (4.8 s). Tests: 10 new + tenancy test covers
  the new routes; full suite 212 passed. Migration 013 applied to the real database (additive).
- **Phase 4 done (13 Dec).** Story writer gets series, cast (the bible's descriptions win), drawable vocabulary and
  kids rules; story model `gemini-3.5-flash` (setting GEMINI_STORY_MODEL) with automatic fallback to the default model
  and a 5-minute rest when it is overloaded (it returned 503 all evening). Checklist review by a second, cheaper call
  replaces the writer's self-grade (shown on the story page). Scripts in two steps (writer → director); the director
  can't change a word (merge enforces it; 1-step path still available with SCRIPT_TWO_STEP=false). Wrong-script words
  (e.g. "कैनopy") are repaired once, then the draft is refused; story titles get a flag. Verified on a copy of the real
  database with real calls: 3 series topics, 2 stories using the cast with question hooks, two Hindi scripts with no
  wrong-script words, correct speakers, locked cast (monkey/red, owl/grey) visible in the render with speaker-following
  shots. Found and fixed during validation: a too-short writer field broke the merge; the fallback writer dropped
  punctuation (now a rule). Tests: 8 new; full suite 220 passed.
- **Phase 5 done (13 Dec).** Checked first: the Gemini key has no image quota (429 on both image models), so
  reference-guided painting needs billing or an OpenAI key. Built: "Storybook" format = each place painted once by the
  image provider (no characters in it) + the locked cast drawn on top by the character engine, with Phase 2 shots;
  reference pictures per cast member (UI button), passed to providers that accept references (Gemini with quota:
  inline images; OpenAI: image edits) for painted formats; picture cache for every pipeline; "no Gemini image quota"
  remembered for an hour + an Inbox alert; picture formats refuse to render with text cards (clear message);
  storyboard (per-shot picture + lines + undrawn items) on the script page, same shot plan as the render; storybook
  places painted for the storyboard are reused by the render. Verified on the copy with real calls: cast reference
  pictures (first attempt drew a girl for the monkey: fixed by species-first prompts with colour words), storybook
  storyboard 12 shots in 51 s, full storybook render with voice 65 s, QC passed, 1080x1920, 32.6 s, cast consistent
  in every shot. Tests: 11 new; full suite 231 passed. Limits: the free illustrator is slow (8–105 s per picture) and
  can't use references; the 2D owl rig is simple.
- **Phase 6 done (13 Dec).** Episodes board (Ideas → Stories → Scripts → Videos → Published, "needs you" marked,
  realtime refresh, "Only what needs you" filter) and one episode page with Idea/Story/Script/Video tabs (story checklist
  and actions, storyboard, inline video). Channel area: Series & cast, Autopilot, Formats, Categories, Settings share a
  tab bar. Menu: Inbox, Episodes, Calendar, Analytics, Channel, Account; old list pages stay reachable ("Full list"
  links, deep links) and light up their area. Inbox on a phone: alerts get a short headline with the explanation below;
  the workers tile no longer says "Not responding" in single-process mode. Verified: production build (24 routes);
  headless Chrome on a copy of the real data, 21 pages × desktop and phone = 42 loads, 0 page errors, 0 sideways
  scroll. Also from the screenshots: an old story used "शराबी" (drunk): Hindi kids-safety terms now match word forms,
  ambiguous words became phrases. Tests: 3 new; full suite 234 passed.
- **Final review (13 Dec).** Whole-branch scan: no debug leftovers or secrets; every new route requires sign-in and
  the tenancy test (all routes, another workspace's ids) passes; storyboard file names are pattern-checked. Fixed in
  review: the story-model rest was shared by all users (a rate limit is per key) and is now per model + key. Docs:
  README sections for series/cast/writing/safety/formats/storyboard/episodes; .env.example story-model settings.
  Cleanup: database copy dropped; files written for copy-only records removed from storage.
  Open (needs the owner): enable YouTube Analytics API in Google Cloud; Gemini image quota (billing) or an OpenAI key
  for reference-guided painting; choose Storybook as the channel format if wanted; create the first series.
  Known limits: cast lock matches characters by exact name; the free illustrator is slow; the 2D rig is simple.
