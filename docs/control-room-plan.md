# Control room: one page for schedules, production and background work

Status, 27 Dec 2026: **steps 1 to 3 are built, and of step 4 the Shorts** (publish by themselves, spare videos). Long videos
do not make themselves yet: their days are saved but start nothing.

How fully automatic works: switch off "I check the script" and "I check the video" for a show that makes its own videos.
- *Script*: the app reads it instead (`script_generation/review.py`): a strict mark plus a comparison with two good Shorts
  of the same show. A weak one is written again once, then dropped with its idea; after 3 ideas the time asks for help,
  and tries up to 3 new ones each following day while there is still time.
  Measured on 17 scripts of this channel: the weak drafts won no comparison, every good Short did or had a higher mark.
  For the Bhakti shows it checks the known event, respect and the lesson instead.
- *Ideas*: a fully automatic show asks nobody. The Bhakti shows use accepted ideas first, then the app's own.
- *Video*: 12 hours before its time it is sent to YouTube as a scheduled video. A video that was finished late can be
  stopped for at least an hour if its time allows, and nothing is sent in the last 30 minutes. **Stop** (Production tab)
  keeps a video here. After it was sent, only YouTube Studio can take it back.
- *It waits for you* when the quality check raised a warning, facts are not checked, a sound has no licence, you changed
  or sent back the script, or the upload failed (tried again every hour). These are in the Inbox.
- *Spare*: 14 hours before a time whose video cannot go out, the next finished one of the show takes its place. Finished
  videos that were not made by the schedule are never used.

How step 3 works: a show makes its Shorts only when its switch "Make the videos by itself" is on; it is **off for every
show at the start**. Every 5 minutes the job "Make videos by schedule" looks at the publish times of the next 3 days and
starts the next missing step: idea, story, script, then it waits for you; after your approval it makes the video, then
it waits again (unless the show is fully automatic, see above). An idea that does not work out is replaced (3 tries), a passing problem is tried
again every hour, and what you stop stays stopped. Unread scripts move to the next empty time, so there is never more
than one video per time. Shows about known events (both Bhakti shows) use only ideas you accepted. Songs are not made.

Built a little differently from the plan below: there are two worker processes, "heavy" (AI and videos) and "side"
(uploads and small jobs). When `make worker` is not running, the web server does the same work with the same buttons.
Taking turns means the two shows share the days between them. `production_slots` holds one row per show and time.

Goal: set each show's schedule for Shorts and long videos in one place, have the app make and publish the videos by
itself, and see and control everything that runs, live, on one page.

## 1. What exists today (checked in the code and the live database)

| Part | Today | Gap |
|---|---|---|
| Show schedule | Days and times per show (`series.schedule`), empty slots are found | Shorts only. It says *when to publish*; nothing makes a video to fill the slot |
| Autopilot | Once a day per channel: ideas, stories, scripts, renders | Off now. Works from channel limits, not from show slots. Holds every script written by the local AI |
| Background work | Runs as threads inside the web server | No queue. A server restart or a code change kills what is running (this happened on 26 Dec) |
| Periodic jobs | 11 jobs, run one after another in one thread | A long job delays all others, including the one that repairs stuck work |
| Stop, pause | None. Failed work can be retried on its own page | No way to stop a render or a script |
| Status | Story runs, script runs, renders, uploads and autopilot runs are five different tables | No single list. The job list (`/api/admin/schedule`) is a small read-only table |
| Live updates | WebSocket with good events and reconnect | Events stay inside one process, unless Redis runs. Periodic jobs send none |
| Long videos | Join 3-20 Shorts of a show (any show); block-world stories and jungle concerts from hand-written sheets | No schedule, no automatic start |

Three facts shape the plan:

1. **This Mac can do one heavy job at a time** (16 GB). Text and pictures share one lock. So "workers" means one heavy
   lane and small side lanes, not many parallel renders.
2. **Local scripts are not yet safe to publish unread.** The scripts published so far needed rewriting by hand. The
   system must support full automation, but each show should earn it.
3. **YouTube sign-in ends after about 7 days.** Unattended publishing stops with it. See section 7.

## 2. The page

Menu: **Control room**, visible only to the administrator. A sixth menu item on computers; on phones it opens from
Home. A show's own Schedule tab stays and edits the same data.

```
CONTROL ROOM                         ● Live    [ ⏸ Pause all ]
┌ Running now ──────────┬ Waiting ─┬ Needs you ─┬ Failed ─┐
│ Block: scene 6 of 11  │    7     │     3      │    1    │
└───────────────────────┴──────────┴────────────┴─────────┘
[ Schedule ] [ Production ] [ Tasks ] [ System ]

Schedule    show              Shorts                Long              I check            Next 7 days
            बंटी का घर          daily 19:00           Sun 11:00 joined  script + video      ✓✓✓✓··✕
            ब्लॉक वर्ल्ड         daily 17:00           –                 script + video      ✓✓✓···
            धिन चक जंगल बैंड     Tue Thu Sat 11:00     –                 needs a song sheet  ✓✓✓

Production  slot               video             Idea  Story  Script  Render  Check  Booked
            Mon 4 Jan 17:00   लावा गुफा…           ✓     ✓      ✓      62 %
            Mon 4 Jan 19:00   बोटू का शेड्यूल       ✓     ✓    waiting for you  [Read script]
            Tue 5 Jan 13:00   –                 failed: AI stopped   [Retry] [Skip] [Use another]

Tasks       [Running] [Waiting] [Paused] [Failed] [Done]    show ▾   type ▾
            Render · Block · लावा गुफा     62 %  scene 6 of 11   4 min   [⏸] [■]
            Script · Bunty · बोटू का…      waiting, 2nd in line          [↑ First] [⏸] [🗑]

System      Heavy worker ● working   Upload worker ● idle     [Restart] [Stop]
            Local AI ● ready   Disk 210 GB free   YouTube sign-in ends in 5 days [Renew]
            Periodic jobs: name · last run · next run · result · [Run now] [⏸]
```

- **Four tabs, one question each:** what is planned, how far is each video, what is running, is the system healthy.
- Clicking any row opens a side panel: steps with times, the error in plain words, technical log, links to the script
  and video. No need to leave the page.
- Only useful buttons are shown (no Resume on something that is not paused). Stop and Delete ask first.
- Failures say what happened and what to do. The technical text is behind "Details".
- Editing a schedule shows its effect before saving: "7 videos a week, about 1 hour of Mac time; clashes with …".

## 3. Schedules

Per show, separately for **Shorts** and **long videos**: days, times (India time), on/off, and two switches:

| "I check the script" | "I check the video" | What happens |
|---|---|---|
| on | on | Stops for you twice. **The start setting for every show** |
| on | off | You approve the script; the rest runs, including upload and booking, when every check passes |
| off | on | Everything is made alone; you approve the finished video |
| off | off | Fully automatic. Anything doubtful still waits for you |

- Work starts **3 days before** a slot and the upload is done at least **24 hours before**, so a sleeping Mac or a
  failure does not cost the slot.
- Not ready in time: use a finished, unbooked video of the same show; if there is none, leave the slot empty and tell
  you. Never publish a half-checked video to fill a slot.
- **One video per time.** Today both Bhakti shows have the same days and time (Mon, Wed, Fri, Sun 13:00). The page
  will show this and offer to take turns.
- **Long videos:** "Joined from Shorts" works for any show with at least 3 new finished Shorts. "Prepared story" uses
  hand-written block stories and concerts, one per slot. New long stories written by the AI are not part of this plan.
- **Jungle band:** songs come from music sheets, so the app can fill a slot only while an unused sheet exists.

## 4. Architecture

```
schedules ─► slot planner ─► production slot ─► tasks ─► worker ─► result
                 ▲              (one per show        (queue in      │
                 └──────────────  and time)  ◄──────  Postgres) ◄───┘
                                      │
                               live events ─► page
```

**Two new tables**

- `production_slots`: show, Short or long, publish time, the two checks, current step, links to idea, script and video, error.
  Unique per show, format and time, so a slot can never be made twice.
- `work_tasks`: type, lane, slot, status (waiting, running, paused, done, failed, stopped), priority, attempt,
  progress, a request (pause or stop), worker, heartbeat, times, error.

Story, script, video and upload tables stay as they are. A task points to them. Every start in the app (New video,
Retry render, Upload, the schedule) goes through one function, so nothing can run without being visible.

**Workers in their own process**

- `make worker` starts a small supervisor that keeps the worker running. The web server no longer does heavy work, so
  restarting it does not kill a render.
- Lanes: **heavy** (AI text, pictures, renders), **upload**, **light** (analytics, cleanup, backup). One task per lane.
- A worker takes a task with a row lock and sends a heartbeat. After a crash the task goes back to waiting; a task
  that has already uploaded is checked on YouTube first, so nothing is uploaded twice.
- **Queue in Postgres, not Celery and Redis.** Postgres already runs, the load is tiny, and pause, order and history
  become simple rows. The old Celery path is removed when the new one has proven itself.
- The worker keeps the Mac awake only while a task runs.

**The old autopilot is retired** when slots take over, so two systems never make videos at once. Its checks (facts,
quality, budget, YouTube limit) are reused.

## 5. Controls: what each button really does

| Button | Effect | Limit |
|---|---|---|
| Pause | Task stops at the next safe point and keeps its place | A picture takes up to about a minute, an AI text answer up to a few minutes |
| Resume | Continues; finished pictures and voices are reused | The step that was cut off is done again |
| Stop | Ends the task; the video stays as it was before | Same wait as Pause |
| Restart | Starts the task again from its first step | |
| Retry | Same task again after a failure | Automatic for passing problems: twice, after 5 and 30 minutes |
| Delete | Removes the task from the list | Never deletes a story, script or video |
| Pause all | Nothing new starts; running tasks pause | Booked YouTube videos still go public |
| Worker stop, start, restart | Finishes to a safe point, then stops or comes back | Needs the supervisor to be running; if it is not, the page says how to start it |
| Periodic job run now, pause | One job | The repair and backup jobs warn before they are paused |

**An upload cannot be paused** and a video already on YouTube cannot be moved or removed by the app; that needs YouTube
Studio. The page says so where it matters. Every action is stored: who, when, what.

## 6. Live updates

- **WebSocket first**, with the client the app already has. The worker writes the task row, then sends a Postgres
  notification with only the task's number; the web server reads the row and pushes it. This works between processes
  without Redis.
- On opening the page and after every reconnect it loads one complete snapshot, so a missed event never leaves a wrong
  status. While the socket is down it asks every 10 seconds and shows "Reconnecting".
- Progress is sent at most once a second per task. A heartbeat older than 60 seconds shows as "not responding", not
  as "running".

## 7. Risks

| Risk | Answer |
|---|---|
| Weak local scripts published by themselves | Two checks per show, both on at the start. The page suggests turning one off only after 10 in a row needed no change |
| Bhakti ideas are vague or invented (seen in tests on 26 Dec: an event that may not be from scripture) | A list of real episodes, checked by you, that the Bhakti shows take turns through. The local AI writes the script, it does not invent the event. Both checks stay on |
| Repeated stories | Repeated-story check on this Mac's AI (built 26 Dec) runs on every idea |
| YouTube sign-in ends weekly | Countdown on the page and a warning 2 days before. The lasting fix is to move the Google project from "Testing" to "In production"; to be checked with you, in your Google account |
| Too much for the Mac | About 24 Shorts a week in today's schedules. Bunty, Gaming and Block take minutes, Bhakti 15-40 minutes; a script about 6 minutes. This fits, if the Mac is awake some hours a day |
| Many similar automatic videos hurt the channel | Weekly result per show; a daily limit for the channel; checks can be turned on again with one click |
| Moving running work to a new system | Built beside the old one, one type of work at a time, with a switch back |

## 8. Build order

| Step | You get | Done when |
|---|---|---|
| 1. See everything | The page with live view of today's work, failures, periodic jobs, system health; both schedules editable for all shows | Every running or failed thing in the app is on the page within 2 seconds; clashes are shown |
| 2. Control everything | Task queue, separate worker, all buttons | Killing the worker in the middle of a render loses nothing; each button is tested in each state; a double upload is impossible in tests |
| 3. Make videos by schedule | Slots fill themselves up to the script or the video | Three shows fill three days of slots with no click except your approvals |
| 4. Publish and long videos | Fully automatic shows, joined long videos, spare videos, retiring the old autopilot | One show runs a week by itself; a failed check always stops before YouTube |

Steps 1 and 2 publish nothing and change no schedule. Fully automatic stays off for every show until you turn it on.

## 9. Your decisions

1. **Checks at the start.** Recommended: both on for every show. Turn them off show by show, Bunty first.
2. **The two Bhakti shows.** Recommended: take turns on the 13:00 days.
3. **Slot not ready.** Recommended: use a spare finished video, else leave it empty.
4. **Name.** "Control room", or another name.
