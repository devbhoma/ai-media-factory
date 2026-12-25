# Shows-first UX plan: connect topics, stories, scripts, cast and videos

Status: proposal, 25 Dec 2026, for review before building. It builds on
[video-templates-ux-flow.md](video-templates-ux-flow.md) (template choice and storyboard) and
[series-cast-plan.md](series-cast-plan.md) (cast data). Those plans are about *what a video looks like*;
this one is about *how you move around the app* now that the channel runs several shows.

## 1. What is wrong today (found in the code, 25 Dec)

1. **The pipeline is six separate lists.** Episodes board, Topics, Stories, Scripts, Videos and Publishing
   each filter and sort on their own. Only the board and Topics mention the show; Stories, Scripts, Videos,
   Publishing and Calendar show no show name and no cast.
2. **One episode has four ids and four pages** (topic, story, script, video). Nothing at the top of any
   page says "this is episode 6 of बंटी का घर, at the script stage", and there is no breadcrumb back.
3. **"Series & cast" is one page with two long lists.** There is no page for a show: you cannot see its
   episodes, its backlog, its next slot, how it performs or who is in it at a glance. A character has no
   page either (where they appeared, which voice they have, how they sound).
4. **Scheduling is channel-wide.** The slots are one list (13:00, 19:00). "Show A daily at 19:00, show B on
   Mon/Wed/Fri/Sun at 13:00" is done by hand with explicit dates.
5. **Navigation is two levels of tabs** (Episodes: 6 tabs, Channel: 5 tabs) and the names drift
   ("Series & cast", "Formats" for templates, "Autopilot").
6. **Things I did with scripts this week because the app has no screen for them:** add a batch of ideas at
   once, read and approve the script lines before rendering, create a guest character and fix their voice,
   hear a voice, see that YouTube sign-in expired, preview a cleanup, see which show a video belongs to
   when booking it.

## 2. Principles

- **The show is the home.** You think "how is बंटी का घर doing", not "list all scripts".
- **An episode is one object** with a stage rail (Idea, Story, Script, Video, Publish), not four pages.
- **Every page says where you are:** show, episode number, stage, template, slot.
- **Lists stay, but are filtered by show by default** and every row carries the show and cast chips.
- **Problems come to you:** YouTube sign-in, upload limit, QC warnings, voice clashes appear on the show
  and in the Inbox, not only inside a render report.

## 3. Target structure

Menu: **Inbox · Shows · Episodes · Calendar · Analytics · Library · Settings**

- **Shows** (new home): cards for each show with next video and its date, ideas in the backlog, last 7 days
  of views, and a health line ("2 videos need you", "no video for 29 Dec").
- **Episodes**: the cross-show board and lists (what exists today), filtered by show, with show chips.
- **Library**: cast (all characters), formats (templates), categories. "Series & cast" and "Formats"
  stop being top-level concepts.
- **Settings** keeps the channel, YouTube connection, Autopilot rules.

### 3.1 Show page (tabs)

| Tab | Contents |
|---|---|
| Overview | Next 5 slots with the video booked (or "empty, make one"), health warnings, last results, one-click "New episode" |
| Episodes | Numbered list: episode no., title, stage, template, slot, views. Batch add ideas from a pasted list. |
| Ideas | The show's topic backlog (today's Topics page, scoped to the show), accept or dismiss, "suggest 10 more" |
| Cast | The show's 6 core characters plus guests; voice play button; add a guest; lock look and voice |
| Schedule | Per show: days of the week, time, auto-book when a video passes review |
| Results | Views, retention, subscribers gained per episode and per format; the show's bar for "this worked" |
| Look & voice | The show's format (template), pace, narrator voice, music rules (today's series form) |

### 3.2 Episode page (one page for the whole chain)

```
बंटी का घर  ›  Episode 14  ›  "पापा का फ़्री नल रिपेयर"        template: Doodle comedy   slot: Tue 29 Dec 19:00
[ Idea ✓ ]──[ Story ✓ ]──[ Script ● needs you ]──[ Video ]──[ Publish ]
```

- The rail is clickable; each stage opens in place (today's topic, story, script, video, publishing pages
  become panels). Old URLs redirect to the right stage so links in notifications keep working.
- **Script stage** gets a review mode: lines shown as a chat, who speaks, voice chip, a checkbox "checked
  against the story" (needed for the Bhakti show), and warnings (English words, shared voices).
- **Video stage:** player, picture check warnings per scene with a thumbnail, re-render this scene, fix
  and re-render, QC override with a reason.
- **Publish stage:** the slot rule of the show is pre-selected; the booked date is shown and movable.

### 3.3 Cast

- **Library → Cast:** every character with a thumbnail, voice chip, "used in 3 shows, 18 episodes".
- **Character page:** look sheet, voice (play a test line, pitch/rate), age rule (kids get kid voices),
  episodes they appear in, continuity notes. Guests can be "promoted" into the cast from an episode.
- Rules visible in the UI: kids get child voices, no two speakers share a voice, 6 core characters per show.

### 3.4 Inbox, Calendar, Analytics

- **Inbox** groups by show; new item types: YouTube sign-in expired, upload limit hit, slot with no video
  in the next 7 days, script waiting for a check.
- **Calendar** colours by show, shows empty slots as "+ make video", and lets you drag a booked video to
  another slot.
- **Analytics** has a show filter and a "compare shows" view (the pilot comparison for 18 Jan).

## 4. Backend needed

| Need | Notes |
|---|---|
| Per-show schedule (weekdays, time, auto-book) | New fields on the series; the slot picker uses the show's rule first, the channel list second |
| Episode chain endpoint | One call returns topic, story, script, episode ids, stage, show, template, slot for any of the four ids |
| Show summary endpoint | Next slots, backlog count, views 7 days, warnings, empty slots |
| `series_id` filter and field on every list | Stories, scripts, videos, publishing, calendar rows |
| Cast appearances and voice test | Which episodes a character is in; render a test line with their voice |
| Script line review | Per-line "checked" flag and a saved reviewer note |
| Batch add ideas | Paste lines "title :: angle", creates and accepts topics for a show |
| YouTube connection health | Show token state and the next expiry in Settings and the Inbox |
| Redirects for old routes | `/topics/:id`, `/stories/:id`, `/scripts/:id`, `/production/:id` map to the episode page |

## 5. Build order (each phase ships something usable)

| Phase | What | Days |
|---|---|---|
| P1. Connect what exists | Show and template chips on every row; show filter on all lists; breadcrumb and stage rail at the top of the topic, story, script and video pages; episode chain endpoint | 3–4 |
| P2. Show page | Shows list, show page with Overview, Episodes, Ideas, Cast, Results; show summary endpoint | 5 |
| P3. Per-show schedule | Schedule tab, slot rule used by release and the calendar, empty-slot warnings in Inbox | 3 |
| P4. One episode page | Merge the four detail pages into stages; redirects; script review mode; scene-level video fixes | 6–8 |
| P5. Cast library and character page | Voice test, appearances, guest promotion, voice and age rules | 4 |
| P6. Inbox, Calendar, Analytics by show | Grouped inbox, coloured calendar with drag, show compare | 4 |
| P7. Clean-up | New menu, rename Formats and Series and cast, remove duplicated tabs, empty states | 2 |

About 27–30 working days in total. P1 and P3 give the most for the least; P4 is the biggest change and
should come after the show page proves the layout.

## 6. Decisions needed

1. **Name:** call it **Show** in the app (series stays the technical word)?
2. **Order:** start with P1 + P3 (connect the lists and per-show schedules), then P2?
3. **Old URLs:** keep redirecting indefinitely, or drop them after P4?
4. **Mobile:** is the studio used on a phone? If yes, the stage rail and show cards must work there first.
5. **Bhakti review:** keep the "checked against the story" box as a hard gate before render, or advisory?
