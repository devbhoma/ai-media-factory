# AI Media Factory: multi-user, multi-channel, multi-platform plan

Status: **approved 13 December 2026.**

Decisions: invite-only sign-up by the administrator; Instagram and Facebook after YouTube; users bring their own AI keys; host on the Mac mini first; the current channel is made for kids; sign-in by email or phone number and password.

Built so far (first part of phases 0 and 1): users, workspaces, invitations, per-workspace AI keys, encrypted tokens, workspace isolation in the application and ORM, made-for-kids setting, corrected upload quota.

Not yet built from phase 1: `workspace_id` on every table with Postgres row-level security, cookie-only sessions with refresh tokens, team roles beyond owner, email verification and password reset, audit log. Password hashing uses scrypt rather than Argon2id.
Date: 13 December 2026. Reviewed at branch `stage`.

## 1. Recommendations in short

1. **Keep the codebase. Do not rebuild.** The content pipeline, renderer, autopilot, inbox and realtime layer are reusable.
2. **Stay a modular monolith** (FastAPI, Postgres, Redis, Celery, Next.js). Separate the worker processes, not the services.
3. **The workspace is the tenant.** Every tenant row carries `workspace_id`, enforced in the application and again by Postgres row-level security.
4. **Separate "channel" from "social account".** A channel is a content brand with its own settings. It publishes to one or more connected accounts.
5. **One video, many publications.** Each destination gets its own metadata, schedule, status and analytics.
6. **Start platform app reviews early.** They depend on outside parties and can block a phase that is otherwise finished.
7. **Ship in phases.** The app keeps working for you after each one.

## 2. Current architecture

```
Next.js ──REST + WebSocket──> FastAPI ──> Postgres
                                 │
                                 └─> Redis ──> Celery (default, media, beat) ──> FFmpeg / LLM / YouTube
```

With `RUN_JOBS_INLINE=true` (your current setting), jobs run inside the API process.

### What can be reused

| Area | Modules | Change needed |
|---|---|---|
| Content pipeline | `trend_research`, `topic_scoring`, `stories`, `script_generation`, `content_config` | Pass channel and workspace explicitly |
| Production | `video_types`, `video_rendering`, `voice_generation`, `image_generation` | Add workspace storage paths and output profiles |
| Automation | `automation`, `autopilot`, `ops` (alerts, sweeper, quota) | Per-channel run state and fair scheduling |
| Learning | `analytics` | Key by publication, not episode |
| Realtime | `realtime/` | Already channel-scoped; add membership checks |
| Frontend | pages, components, realtime hooks | Add scoping, switchers, onboarding |

### What blocks multi-user today

| Finding | Where | Effect |
|---|---|---|
| One login taken from `ADMIN_USERNAME` / `ADMIN_PASSWORD` | `api/deps.py`, `api/routes.py` | No users or roles |
| "Current channel" is always the oldest channel, used throughout | `modules/channels/service.py` (`current_channel`) | No second channel; the biggest refactor |
| OAuth tokens stored as plain text | `oauth_credentials` | A database leak exposes the YouTube account |
| Login token in `localStorage`, no revocation | `core/security.py`, `frontend/src/lib/api.ts` | Weak sessions |
| One publishing job per episode | `publishing_jobs` unique on `episode_id` | No cross-posting |
| YouTube is hard-coded (IDs, routes, settings) | `publishing`, `episodes` | No other platforms |
| Made-for-kids is refused | `update_settings` | A children's cartoon channel cannot be configured lawfully |
| Narration language limited to `en` and `hi` | `schemas/script.py` | Blocks further languages |
| Category tree (about 1,100 rows) is copied per channel | `categories` | Grows badly with many channels |
| Media stored in flat folders | `storage/` | No per-tenant quota or deletion |
| Scheduled research loops over channels one by one | `workers/tasks.py` | One slow channel delays the rest |
| Upload quota assumed to cost 1,600 units | `modules/ops/quota.py` | Now outdated; limits uploads far below what Google allows |

## 3. Target architecture

```
Browser
  └─ Next.js (app, onboarding, admin)
       └─ FastAPI /api/v1  ── auth ─ tenant context ─ permission check
            ├─ identity        users, sessions, workspaces, roles
            ├─ channels        profiles, settings, destinations
            ├─ content         categories, topics, stories, scripts
            ├─ production      videos, renditions, assets
            ├─ distribution    connectors, publications, calendar
            ├─ automation      workflows, runs, jobs
            ├─ insights        analytics, recommendations
            └─ platform        usage, plans, notifications, audit
       Postgres (RLS) · Redis (queues, events) · Object storage (local first, S3-compatible later)
Workers: llm · render · publish · analytics · scheduler
```

## 4. Data model

```mermaid
erDiagram
  USER ||--o{ MEMBERSHIP : has
  WORKSPACE ||--o{ MEMBERSHIP : has
  WORKSPACE ||--o{ CHANNEL : owns
  WORKSPACE ||--o{ SOCIAL_ACCOUNT : connects
  CHANNEL ||--o{ DESTINATION : publishes_to
  SOCIAL_ACCOUNT ||--o{ DESTINATION : used_by
  CHANNEL ||--o{ TOPIC : has
  TOPIC ||--o{ STORY : has
  STORY ||--o{ SCRIPT : has
  SCRIPT ||--o| VIDEO : renders
  VIDEO ||--o{ RENDITION : has
  VIDEO ||--o{ PUBLICATION : distributed_as
  DESTINATION ||--o{ PUBLICATION : receives
  PUBLICATION ||--o{ METRIC_SNAPSHOT : measured_by
  WORKSPACE ||--o{ JOB : queues
  WORKSPACE ||--o{ USAGE_EVENT : consumes
```

### New tables

| Table | Key contents |
|---|---|
| `users` | email (unique), password hash, full name, mobile, verified time, status |
| `sessions` | user, hashed refresh token, expiry, revoked time, device |
| `workspaces`, `memberships`, `invitations` | tenant, plan, role per user |
| `social_accounts` | workspace, provider, external id, encrypted tokens, scopes, expiry, health |
| `channel_destinations` | channel, social account, default metadata and visibility |
| `publications` | video, destination, rendition, overrides, schedule, status, external id, URL, error, idempotency key |
| `renditions` | video, output profile, file, size, duration, checks |
| `jobs` | workspace, channel, type, priority, status, attempts, lock, progress |
| `workflows` | per channel: state (running, paused, stopped), rules, schedule |
| `usage_events`, `plans`, `quota_counters` | metering and limits |
| `notifications`, `audit_logs` | activity and who did what |

### Changes to existing tables

- `channels`: add `workspace_id`, time zone, AI model preferences, `made_for_kids`.
- All tenant tables (topics, scripts, episodes, assets, scene renders, analytics, characters and so on): add `workspace_id`, backfill, then make it required.
- `oauth_credentials` moves into `social_accounts`.
- `publishing_jobs` becomes `publications`.
- `categories`: one shared read-only catalogue (`workspace_id` empty) plus per-channel selections and custom entries. Nested subcategories stay.
- `api_usage` becomes `usage_events`.

`episodes` keeps its table name; the interface calls it "video". This avoids a risky rename.

## 5. API and frontend

### API

- New routes under `/api/v1/workspaces/{ws}/...` and `/api/v1/channels/{channel}/...`.
- One dependency resolves user, workspace, role and channel. Services receive that context and never look up a "current" channel.
- Records outside your workspace return 404, not 403.
- Existing `/api/...` routes stay as aliases to your default channel until the frontend has moved.

### Roles

| Role | Can do |
|---|---|
| Owner | Everything, including billing and deleting the workspace |
| Admin | Members, channels, integrations, automation |
| Editor | Topics, scripts, videos |
| Reviewer | Approve, reject, publish |
| Viewer | Read only |

Only Owner is needed at first. The permission check exists from the start, so adding team members later is a user-interface task.

### Frontend routes

```
/register  /login  /verify  /reset-password  /onboarding
/w/[ws]                      overview across all channels
/w/[ws]/channels             list and add
/w/[ws]/c/[channel]/         inbox · topics · scripts · videos · calendar · automation · analytics · settings
/w/[ws]/library              media and assets
/w/[ws]/integrations         connected accounts and their health
/w/[ws]/activity             notifications and audit log
/w/[ws]/usage                usage, limits, billing
/w/[ws]/settings             workspace, members
/account                     profile, password, sessions
```

Workspace and channel switchers sit in the header. "All channels" is a choice in the switcher for overview, calendar and analytics. WebSocket events keep replacing polling.

## 6. Onboarding

| Step | Required | Default if skipped |
|---|---|---|
| 1. Register and verify email | Yes | |
| 2. Name the workspace | Yes | "<name>'s workspace" |
| 3. Choose platforms | Yes | YouTube |
| 4. Connect an account | No | Create and review content; publishing stays off |
| 5. Categories and subcategories | Yes (at least one) | |
| 6. Audience, language, made-for-kids | Yes | |
| 7. Format, style, characters, voice | No | Preset for the category |
| 8. Videos per day | No | 1 |
| 9. Publishing times and automation | No | Manual approval |
| 10. Review and activate | Yes | |

Progress is saved after each step. Activation runs a preflight (account healthy, voice and AI keys available, quota left) and offers one sample video first.

## 7. Social platform integration

### One connector interface

```python
class Connector(Protocol):
    provider: str
    capabilities: Capabilities   # formats, limits, scheduling, thumbnails, analytics
    def authorization_url(state) -> str
    def exchange_code(code) -> Tokens
    def refresh(tokens) -> Tokens
    def list_accounts(tokens) -> list[Account]
    def validate(rendition, metadata) -> list[Problem]
    def publish(publication) -> PublishResult        # resumable, safe to retry
    def poll_status(publication) -> Status
    def fetch_metrics(publication) -> Metrics
    def revoke(account) -> None
```

A new platform is one connector package plus registry entry. The core reads `capabilities` and never branches on the platform name. We schedule publishing ourselves for every platform, and use native scheduling only as an option.

### Platform limits and approvals

YouTube rows were checked against Google's documentation. **The rest come from third-party developer guides that sometimes disagree; confirm each against the official documentation before building it.**

| Platform | What you need | Limits to design around |
|---|---|---|
| YouTube | Google OAuth app verification before outside users connect | 100 uploads per day by default, **shared by all users of the app**; more needs an audit. Unverified projects are no longer forced to private (changed 2 November 2026) |
| Instagram Reels | Meta app review and business verification; professional account | Daily publishing cap (reported as 25, 50 or 100) |
| Facebook Reels | Same Meta app; Page access | Page publishing only |
| TikTok | App audit | Until audited: private posts only, to private accounts, at most 5 users per day. About 15 posts per creator per day |
| X | Paid pay-per-use API | About $0.015 per post, $0.20 per post with a link |
| LinkedIn | Personal posting is self-serve; company pages and analytics need Community Management API approval | Low call limits on the development tier |

All of them need a public HTTPS domain, a privacy policy, terms of service and a data deletion process. Some fetch the video from a URL, so media needs short-lived public links.

Sources: [YouTube quota costs](https://developers.google.com/youtube/v3/determine_quota_cost), [YouTube revision history](https://developers.google.com/youtube/v3/revision_history), [YouTube audits](https://developers.google.com/youtube/data/guides/quota_and_compliance_audits), [TikTok guide](https://skedcast.com/resources/guides/tiktok-content-posting-api), [Instagram limits](https://blog.lots.social/instagram-api-publishing-limits-and-requirements), [X pricing](https://reeling.app/blog/x-api-pricing), [LinkedIn access](https://learn.microsoft.com/en-us/linkedin/marketing/increasing-access?view=li-lms-2026-06).

## 8. Cross-platform distribution

1. Render one vertical 9:16 master with captions inside the safe area shared by all platforms.
2. Each connector checks it. A rendition is created only when needed (duration, ratio, size, codec).
3. Re-encoding is cheap. Shortening is not: a shorter cut needs its own script variant, so ask for the target platforms **before** writing the script.
4. Titles, captions, hashtags and cover image are generated per platform, and editable before publishing.
5. Each publication succeeds, fails and retries on its own.

## 9. Jobs and automation

```
Discover → Score → Select → Script → [approve] → Scenes + voice → Render → Quality check
   → [approve] → Publish (per destination) → Metrics → Learn → repeat
```

- The `jobs` table is the source of truth; Celery only executes. A lost Redis message does not lose work.
- A dispatcher releases jobs with limits per channel and per workspace, and rotates between workspaces so one heavy user cannot fill the render queue.
- Priority: user-clicked, then due-to-publish, then scheduled generation.
- Every step is idempotent and resumes from its last completed step. Publishing checks for an existing upload before retrying, so it never posts twice.
- Start, pause, resume, stop and retry are states on the channel's workflow, checked between steps.
- Retries back off. Repeated authentication or quota errors pause that destination only and notify the owner.

## 10. Security and isolation

- Passwords hashed with Argon2id. Email verification and password reset.
- Short access tokens, rotating refresh tokens in `httpOnly` cookies, CSRF protection, session revocation.
- Rate limits on login, registration and generation.
- Row-level security: the API and workers use a non-owner database role and set the workspace on every transaction.
- OAuth tokens encrypted with AES-GCM; the key is kept outside the database and can be rotated.
- Media under `ws/{workspace}/{channel}/...`, served only after a permission check or by expiring signed link.
- Budgets per workspace for AI spend, renders and storage, checked before a job starts.
- Audit log for sign-ins, connections, approvals, publishing and deletion. Workspace export and delete.
- A test suite that calls every route as the wrong user and expects refusal. New routes are included automatically.

## 11. Resources, cost and monitoring

- **Now, Mac mini M4 16 GB:** one render at a time, a few parallel AI calls, local voice, a storage quota and retention per workspace. Measure render minutes per video in phase 0, since that sets how many users one machine can serve.
- **Later:** render workers on other machines pulling the same queue, object storage (for example Cloudflare R2), managed Postgres and Redis.
- **AI keys:** platform keys with per-plan budgets, with "bring your own key" as an option.
- **Billing readiness:** meter renders, AI tokens, storage and publications from phase 1; add a payment provider only when you decide to charge.
- **Monitoring:** structured logs with workspace and job ids, queue depth and age, failure rate per connector, alerts in the inbox.

## 12. Migration

Method: **add, backfill, switch, then remove.** Each step is a separate Alembic revision.

1. Back up the database and media, and rehearse on a restored copy.
2. Add the new tables and nullable `workspace_id` columns.
3. Run a one-time script that:
   - creates the default owner account (your email, name and mobile, with the password supplied at run time and stored only as a hash; it is never written to a file in the repository);
   - creates the default workspace;
   - assigns the existing channel and all its topics, stories, scripts, videos, publishing history and settings to it;
   - moves the YouTube connection into `social_accounts`, encrypted;
   - converts the 10 publishing jobs into publications;
   - creates a destination linking the channel to that YouTube account.
4. Check that row counts match and that every video opens and shows its YouTube link.
5. Make `workspace_id` required and switch on row-level security.
6. Remove the admin environment login and old columns after one stable release.

Existing files stay where they are; new files use the new paths. You should not need to reconnect YouTube if the same Google client is kept.

## 13. Testing

| Layer | Check |
|---|---|
| Existing tests | Stay green in every phase |
| Isolation | Two-workspace matrix over every route, WebSocket, media link and worker |
| Migration | Run on a copy of real data; compare counts and files |
| Connectors | Contract tests with fake platforms; one manual real publish per platform |
| Jobs | Kill workers mid-step; confirm resume with no duplicate post |
| Fairness | Many queued jobs from one workspace must not starve another |
| Interface | Browser test of register → onboarding → approve → publish |

## 14. Challenges

| Challenge | Response |
|---|---|
| Platform approvals are slow or refused | Apply in phase 0; offer "download and post manually" meanwhile |
| Shared YouTube upload limit | Meter per workspace, request an increase early |
| Mass-produced content can be demonetised or removed | Originality checks, review by default, AI disclosure flags, a cap on daily posts |
| Children's content has legal duties | Per-channel made-for-kids setting passed to each platform |
| Copyright of music, characters and footage | Licensed library only; record the source of every asset |
| One machine renders everything | Queue fairness now, more render workers later |
| Removing "current channel" touches much code | Do it behind the old routes, module by module |

## 15. Roadmap

Size: S small, M medium, L large.

| Phase | Deliverable | Size | Depends on | You can then |
|---|---|---|---|---|
| 0. Groundwork | Backup routine, CI, render timing, quota fix, domain and legal pages, submit app reviews | S | | Upload without the outdated quota limit |
| 1. Accounts and tenancy | Users, sessions, workspaces, roles, `workspace_id`, migration, row-level security, token encryption | L | 0 | Sign in with your own account; others are isolated |
| 2. Multiple channels | Remove `current_channel`, per-channel settings, several YouTube accounts, switchers | L | 1 | Run gaming, cartoon and education channels |
| 3. Onboarding and dashboard | Registration flow, wizard, overview, notifications | M | 2 | Invite outside users (needs Google verification) |
| 4. Job system | `jobs` table, fairness, limits, start/pause/stop/retry | M | 2 | Run channels side by side safely |
| 5. Publishing core | Connector interface, publications, renditions, YouTube moved onto it, unified calendar | M | 2 | Manage destinations per video |
| 6. Meta | Instagram and Facebook Reels | M | 5, Meta approval | Cross-post |
| 7. Others | TikTok, then LinkedIn, then X | M | 5, approvals | Publish everywhere chosen |
| 8. SaaS operations | Plans, quotas, billing, team invitations, cloud workers, object storage | L | 3, 4 | Charge and scale |

Phases 3 and 4 can run in parallel. The content-quality work still open from the earlier plan (story bible, character consistency, visual quality checks) is separate and can follow phase 2.

**Recommended first release:** phases 0 to 2, YouTube only. It gives real multi-user and multi-channel use without waiting on any new platform approval.

## 16. Decisions needed

1. Who is this for first: you and a few invited people, or public sign-up? (Public sign-up pulls Google verification, billing and abuse controls forward.)
2. Which platform comes after YouTube?
3. Do users bring their own AI keys, or do you supply them with limits?
4. Where will it be hosted first: your Mac mini with a public domain, or a cloud server?
5. Do you want made-for-kids channels?
6. Is email and password enough, or do you want Google sign-in or mobile OTP too? (OTP costs money per message.)
