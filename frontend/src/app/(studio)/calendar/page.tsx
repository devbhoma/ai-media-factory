"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Banner, EmptyState, GhostButton, PageHeader, StatusBadge } from "@/components/Shell";
import { getSchedule, Schedule, ScheduleEntry } from "@/lib/api";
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

export default function CalendarPage() {
  const [schedule, setSchedule] = useState<Schedule | null>(null);
  const [days, setDays] = useState(30);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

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
      <PageHeader
        kicker="Insights"
        title="Publishing calendar"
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
      {loading && !schedule ? <p role="status" className="text-muted">Loading the schedule…</p> : null}

      {schedule ? (
        <div className="grid gap-5 lg:grid-cols-[1.4fr_1fr]">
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
              <GhostButton className="px-3 py-1.5 text-xs" onClick={() => load()}>
                Refresh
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
