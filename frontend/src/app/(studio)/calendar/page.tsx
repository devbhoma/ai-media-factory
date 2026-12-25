"use client";

import Link from "next/link";
import { PublishTabs } from "@/components/ChannelTabs";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Banner, EmptyState, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import {
  getSchedule,
  ReadyVideo,
  releaseEpisode,
  releaseEpisodes,
  Schedule,
  ScheduleEntry,
  syncSchedule,
} from "@/lib/api";
import { formatIST, formatISTDay, formatISTTime, istDayKey, privacyLabel, publishStatusLabel, Tone } from "@/lib/labels";
import { useRealtimeEvent, useRealtimeReconnect } from "@/lib/realtime";

type Row = { kind: "booked"; entry: ScheduleEntry; when: string } | { kind: "free"; when: string };

function statusTone(status: string): Tone {
  if (status === "uploaded") return "good";
  if (status === "failed") return "bad";
  if (status === "uploading") return "accent";
  return "neutral";
}

const RANGES = [7, 14, 30, 60];

function errorText(err: unknown, fallback: string) {
  return err instanceof Error ? err.message : fallback;
}

function ReadyRow({
  video,
  busy,
  onBook,
  onOverride,
}: {
  video: ReadyVideo;
  busy: boolean;
  onBook: () => void;
  onOverride: (reason: string) => void;
}) {
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  return (
    <li className="rounded-2xl border border-line bg-card/70 px-3 py-2.5 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <Link className="min-w-0 basis-full font-medium hover:underline sm:flex-1 sm:basis-0 sm:truncate" href={`/production/${video.episode_id}`}>
          {video.title || "Untitled video"}
        </Link>
        {video.duration_seconds ? <span className="text-xs text-muted">{Math.round(video.duration_seconds)} s</span> : null}
        {video.passed_checks ? (
          <>
            <StatusBadge tone="good">Passed checks</StatusBadge>
            <PrimaryButton className="px-3 py-1.5 text-xs" disabled={busy} onClick={onBook}>
              Book next slot
            </PrimaryButton>
          </>
        ) : (
          <>
            <StatusBadge tone="bad">Failed checks</StatusBadge>
            {!asking ? (
              <GhostButton className="px-3 py-1.5 text-xs" disabled={busy} onClick={() => setAsking(true)}>
                Publish anyway…
              </GhostButton>
            ) : null}
          </>
        )}
      </div>
      {!video.passed_checks && video.failures.length ? (
        <ul className="mt-1.5 list-disc pl-5 text-xs text-muted">
          {video.failures.map((failure) => (
            <li key={failure}>{failure}</li>
          ))}
        </ul>
      ) : null}
      {asking ? (
        <form
          className="mt-2 flex flex-wrap items-center gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (reason.trim()) onOverride(reason.trim());
          }}
        >
          <label className="sr-only" htmlFor={`reason-${video.episode_id}`}>
            Why should this video go out despite the failed checks?
          </label>
          <input
            id={`reason-${video.episode_id}`}
            className="min-w-0 flex-1 rounded-full border border-line bg-white px-3 py-1.5 text-xs"
            placeholder="Why is it fine to publish? e.g. I watched it, the boat warning is wrong"
            value={reason}
            maxLength={500}
            onChange={(event) => setReason(event.target.value)}
            autoFocus
          />
          <PrimaryButton type="submit" className="px-3 py-1.5 text-xs" disabled={busy || !reason.trim()}>
            Book next slot
          </PrimaryButton>
          <GhostButton type="button" className="px-3 py-1.5 text-xs" onClick={() => setAsking(false)}>
            Cancel
          </GhostButton>
        </form>
      ) : null}
    </li>
  );
}

export default function CalendarPage() {
  const [schedule, setSchedule] = useState<Schedule | null>(null);
  const [days, setDays] = useState(30);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setSchedule(await getSchedule(days));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the schedule");
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    setLoading(true);
    load();
  }, [load]);

  const act = useCallback(
    async (key: string, work: () => Promise<string>) => {
      setBusy(key);
      setError("");
      setNotice("");
      try {
        setNotice(await work());
      } catch (err) {
        setError(errorText(err, "That did not work"));
      } finally {
        setBusy("");
        load();
      }
    },
    [load],
  );

  const book = (video: ReadyVideo, override_reason?: string) =>
    act(video.episode_id, async () => {
      const job = await releaseEpisode(video.episode_id, override_reason ? { override_reason } : {});
      return job.scheduled_for
        ? `“${video.title || "Video"}” is uploading and goes public ${formatIST(job.scheduled_for)}.`
        : `“${video.title || "Video"}” is uploading.`;
    });

  const bookAll = (videos: ReadyVideo[]) =>
    act("all", async () => {
      const { results } = await releaseEpisodes(videos.map((video) => video.episode_id));
      const ok = results.filter((row) => row.ok).length;
      const failed = results.filter((row) => !row.ok);
      return failed.length
        ? `${ok} booked, one per slot. ${failed.length} could not be booked: ${failed.map((row) => row.error).join("; ")}`
        : `${ok} videos booked, one per slot. Extra uploads wait for YouTube's daily limit and keep their slots.`;
    });

  const refreshFromYouTube = () =>
    act("sync", async () => {
      const out = await syncSchedule();
      return out.changed
        ? `${out.changed} video${out.changed === 1 ? "" : "s"} updated from YouTube.`
        : "Everything matches YouTube.";
    });

  useRealtimeEvent(["publish.completed", "publish.failed", "publish.started"] as const, () => {
    load();
  });
  useRealtimeReconnect(() => {
    load();
  });

  const { upcomingDays, recent } = useMemo(() => {
    const now = Date.now();
    const upcoming: Row[] = [];
    const past: ScheduleEntry[] = [];
    for (const entry of schedule?.entries || []) {
      if (!entry.when) continue;
      if (entry.scheduled && Date.parse(entry.when) >= now) upcoming.push({ kind: "booked", entry, when: entry.when });
      else past.push(entry);
    }
    for (const slot of schedule?.free_slots || []) {
      upcoming.push({ kind: "free", when: slot });
    }
    upcoming.sort((a, b) => Date.parse(a.when) - Date.parse(b.when));
    const byDay = new Map<string, Row[]>();
    for (const row of upcoming) {
      const key = istDayKey(row.when);
      byDay.set(key, [...(byDay.get(key) || []), row]);
    }
    past.sort((a, b) => Date.parse(b.when || "") - Date.parse(a.when || ""));
    return { upcomingDays: [...byDay.entries()], recent: past };
  }, [schedule]);

  return (
    <div>
      <PublishTabs />
      <PageHeader
        kicker="Publishing"
        title="Calendar"
        subtitle={
          schedule?.slots_ist.length
            ? `Daily slots (IST): ${schedule.slots_ist.join(", ")}. Empty slots are filled by Approve & schedule or auto-publish.`
            : "Booked uploads and the free publish slots ahead."
        }
        action={
          <>
            <div className="flex gap-1">
              {RANGES.map((range) => (
                <button
                  key={range}
                  type="button"
                  onClick={() => setDays(range)}
                  className={`rounded-full border px-3 py-1.5 text-xs font-medium ${
                    days === range ? "border-ink bg-ink text-white" : "border-line bg-card text-muted hover:border-ink/40"
                  }`}
                >
                  {range}d
                </button>
              ))}
            </div>
            <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm hover:border-ink/40" href="/automation">
              Edit slots
            </Link>
          </>
        }
      />

      {error ? (
        <Banner tone="bad">
          {error}{" "}
          <button type="button" className="font-semibold underline" onClick={() => load()}>
            Retry
          </button>
        </Banner>
      ) : null}
      {notice ? <Banner tone="good">{notice}</Banner> : null}
      {loading && !schedule ? <p role="status" className="text-muted">Loading the schedule…</p> : null}

      {schedule?.ready?.length ? (
        <section className="desk-card mb-5 p-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-display text-2xl">Ready to publish ({schedule.ready.length})</h2>
              <p className="text-xs text-muted">
                Booking uploads the video now as scheduled; YouTube makes it public at the slot, even if this computer is
                asleep.
              </p>
            </div>
            {schedule.ready.filter((video) => video.passed_checks).length > 1 ? (
              <PrimaryButton
                className="px-3 py-1.5 text-xs"
                disabled={!!busy}
                onClick={() => bookAll(schedule.ready!.filter((video) => video.passed_checks))}
              >
                Book all that passed (one per slot)
              </PrimaryButton>
            ) : null}
          </div>
          <ul className="space-y-2">
            {schedule.ready.map((video) => (
              <ReadyRow
                key={video.episode_id}
                video={video}
                busy={busy === video.episode_id || busy === "all"}
                onBook={() => book(video)}
                onOverride={(reason) => book(video, reason)}
              />
            ))}
          </ul>
        </section>
      ) : null}

      {schedule ? (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <section>
            <h2 className="mb-2 font-display text-2xl">Upcoming</h2>
            {upcomingDays.length === 0 ? (
              <EmptyState title="Nothing booked" description="No scheduled uploads or free slots in this range." />
            ) : (
              <div className="space-y-4">
                {upcomingDays.map(([day, rows]) => (
                  <div key={day} className="desk-card p-4">
                    <h3 className="text-sm font-semibold">{formatISTDay(day)}</h3>
                    <ul className="mt-2 space-y-2">
                      {rows.map((row) =>
                        row.kind === "booked" ? (
                          <li key={`b-${row.entry.episode_id}-${row.when}`}>
                            <Link
                              href={`/production/${row.entry.episode_id}`}
                              className="flex flex-wrap items-center gap-3 rounded-2xl border border-line bg-card/70 px-3 py-2.5 text-sm transition hover:border-ink/40"
                            >
                              <span className="w-16 shrink-0 font-display text-lg">{formatISTTime(row.when)}</span>
                              <span className="min-w-0 flex-1 truncate font-medium">{row.entry.title || "Untitled video"}</span>
                              <StatusBadge tone={statusTone(row.entry.status)}>{publishStatusLabel(row.entry.status)}</StatusBadge>
                            </Link>
                          </li>
                        ) : (
                          <li
                            key={`f-${row.when}`}
                            className="flex items-center gap-3 rounded-2xl border border-dashed border-line px-3 py-2.5 text-sm text-muted"
                          >
                            <span className="w-16 shrink-0 font-display text-lg">{formatISTTime(row.when)}</span>
                            <span className="flex-1">Free slot</span>
                          </li>
                        ),
                      )}
                    </ul>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section>
            <div className="mb-2 flex items-center justify-between gap-2">
              <h2 className="font-display text-2xl">Recent</h2>
              <GhostButton className="px-3 py-1.5 text-xs" disabled={busy === "sync"} onClick={refreshFromYouTube}>
                {busy === "sync" ? "Checking YouTube…" : "Refresh from YouTube"}
              </GhostButton>
            </div>
            <div className="desk-card p-4">
              {recent.length === 0 ? (
                <p className="text-sm text-muted">No uploads in the last 7 days.</p>
              ) : (
                <ul className="divide-y divide-line">
                  {recent.map((entry) => (
                    <li key={`${entry.episode_id}-${entry.when}`} className="py-2.5 text-sm">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <Link className="min-w-0 flex-1 truncate font-medium hover:underline" href={`/production/${entry.episode_id}`}>
                          {entry.title || "Untitled video"}
                        </Link>
                        <StatusBadge tone={statusTone(entry.status)}>{publishStatusLabel(entry.status)}</StatusBadge>
                      </div>
                      <p className="mt-0.5 text-xs text-muted">
                        {formatIST(entry.when)} · {privacyLabel(entry.privacy)}
                        {entry.youtube_video_id ? (
                          <>
                            {" · "}
                            <a
                              className="underline"
                              href={`https://youtube.com/shorts/${entry.youtube_video_id}`}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              YouTube ↗
                            </a>
                          </>
                        ) : null}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </div>
      ) : null}
    </div>
  );
}
