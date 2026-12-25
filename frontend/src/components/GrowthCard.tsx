"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { GhostButton } from "@/components/Shell";
import { api } from "@/lib/api";
import { formatIST } from "@/lib/labels";

type Change = { since: string; full_period: boolean; subscribers: number; views: number };
type GrowthVideo = {
  episode_id: string;
  title: string | null;
  youtube_video_id: string;
  published_at: string | null;
  views: number;
  likes: number;
};
type Growth = {
  as_of: string | null;
  totals: { subscribers: number; views: number; videos: number } | null;
  week: Change | null;
  previous_week: { subscribers: number; views: number } | null;
  subscribers_per_1000_views: number | null;
  week_videos: GrowthVideo[];
  upcoming: GrowthVideo[];
  by_series: { series: string; videos: number; average_views: number; total_views: number }[];
  plan: {
    start: string;
    day: number;
    series: string | null;
    episodes: { done: number; target: number; booked: number };
    subscribers: { now: number | null; target: number };
    best_video_views: { now: number; target: number };
  } | null;
  milestones: {
    name: string;
    subscribers: number;
    shorts_views_90d: number;
    subscribers_now: number | null;
    views_90d_now: number | null;
    views_90d_since: string | null;
  }[];
};

const n = (value: number | null | undefined) => (value == null ? "—" : value.toLocaleString("en-IN"));

function Progress({ label, now, target, note }: { label: string; now: number | null; target: number; note?: string }) {
  const pct = now == null ? 0 : Math.min(100, Math.round((now / target) * 100));
  return (
    <div>
      <div className="flex justify-between gap-2 text-xs">
        <span className="font-medium">{label}</span>
        <span className="text-muted">
          {n(now)} / {n(target)}
        </span>
      </div>
      <div className="mt-1 h-2 overflow-hidden rounded-full bg-black/5" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
        <div className="h-full rounded-full bg-accent" style={{ width: `${pct}%` }} />
      </div>
      {note ? <p className="mt-0.5 text-[11px] text-muted">{note}</p> : null}
    </div>
  );
}

function Delta({ now, before }: { now: number; before: number | undefined }) {
  if (before == null) return null;
  const diff = now - before;
  if (diff === 0) return <span className="text-muted"> (same as the week before)</span>;
  return (
    <span className={diff > 0 ? "text-good" : "text-bad"}>
      {" "}
      ({diff > 0 ? "+" : ""}
      {n(diff)} vs the week before)
    </span>
  );
}

export function GrowthCard() {
  const [growth, setGrowth] = useState<Growth | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Growth>("/api/growth").then(setGrowth).catch((err) => setError(err.message));
  }, []);

  const refresh = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      setGrowth(await api<Growth>("/api/growth/refresh", { method: "POST" }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not refresh");
    } finally {
      setBusy(false);
    }
  }, []);

  if (!growth) return error ? <p className="desk-card mb-4 p-4 text-sm text-bad">{error}</p> : null;
  const { totals, week, plan } = growth;

  return (
    <section className="desk-card mb-5 space-y-4 p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="font-display text-2xl">Growth this week</h2>
          <p className="text-xs text-muted">
            {growth.as_of ? `Channel totals from YouTube, ${formatIST(growth.as_of)}. Saved daily.` : "No channel totals yet."}
          </p>
        </div>
        <GhostButton className="px-3 py-1.5 text-xs" disabled={busy} onClick={refresh}>
          {busy ? "Checking YouTube…" : "Refresh totals"}
        </GhostButton>
      </div>
      {error ? <p className="text-sm text-bad">{error}</p> : null}

      {totals ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          <div className="rounded-2xl border border-line p-3">
            <p className="text-xs text-muted">Subscribers</p>
            <p className="font-display text-2xl">{n(totals.subscribers)}</p>
            {week ? (
              <p className="text-xs">
                +{n(week.subscribers)} {week.full_period ? "this week" : `since ${week.since}`}
                <Delta now={week.subscribers} before={growth.previous_week?.subscribers} />
              </p>
            ) : null}
          </div>
          <div className="rounded-2xl border border-line p-3">
            <p className="text-xs text-muted">Views</p>
            <p className="font-display text-2xl">{n(totals.views)}</p>
            {week ? (
              <p className="text-xs">
                +{n(week.views)} {week.full_period ? "this week" : `since ${week.since}`}
                <Delta now={week.views} before={growth.previous_week?.views} />
              </p>
            ) : null}
          </div>
          <div className="rounded-2xl border border-line p-3">
            <p className="text-xs text-muted">Subscribers per 1,000 views</p>
            <p className="font-display text-2xl">{growth.subscribers_per_1000_views ?? "—"}</p>
            <p className="text-xs text-muted">How well views turn into fans</p>
          </div>
          <div className="rounded-2xl border border-line p-3">
            <p className="text-xs text-muted">Public videos</p>
            <p className="font-display text-2xl">{n(totals.videos)}</p>
            <p className="text-xs text-muted">{growth.upcoming.length} scheduled</p>
          </div>
        </div>
      ) : (
        <p className="text-sm text-muted">Press Refresh totals to read subscribers and views from YouTube.</p>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {plan ? (
          <div className="space-y-3">
            <h3 className="text-sm font-semibold">
              Plan{plan.series ? `: ${plan.series}` : ""} · day {plan.day} (from {plan.start})
            </h3>
            <Progress label="Episodes published" now={plan.episodes.done} target={plan.episodes.target}
                      note={`${plan.episodes.booked} more scheduled`} />
            <Progress label="Subscribers" now={plan.subscribers.now} target={plan.subscribers.target} />
            <Progress label="Best episode views" now={plan.best_video_views.now} target={plan.best_video_views.target} />
          </div>
        ) : null}
        <div className="space-y-3">
          <h3 className="text-sm font-semibold">Money milestones</h3>
          {growth.milestones.map((milestone) => (
            <div key={milestone.name} className="space-y-1.5">
              <p className="text-xs font-medium">{milestone.name}</p>
              <Progress label="Subscribers" now={milestone.subscribers_now} target={milestone.subscribers} />
              <Progress
                label="Views in 90 days"
                now={milestone.views_90d_now}
                target={milestone.shorts_views_90d}
                note={milestone.views_90d_since ? `Counted since ${milestone.views_90d_since} until 90 days of history exist` : undefined}
              />
            </div>
          ))}
          <p className="text-[11px] text-muted">Approximate thresholds; YouTube Studio's Earn tab has the exact ones for your country.</p>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div>
          <h3 className="mb-1 text-sm font-semibold">Videos out in the last 7 days</h3>
          {growth.week_videos.length === 0 ? (
            <p className="text-xs text-muted">None yet.</p>
          ) : (
            <ul className="divide-y divide-line text-sm">
              {growth.week_videos.map((video) => (
                <li key={video.episode_id} className="flex justify-between gap-2 py-1.5">
                  <Link className="min-w-0 truncate hover:underline" href={`/episodes/${video.episode_id}`}>
                    {video.title || video.youtube_video_id}
                  </Link>
                  <span className="shrink-0 text-muted">{n(video.views)} views</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <h3 className="mb-1 text-sm font-semibold">Average views by show (last 30 days)</h3>
          <ul className="divide-y divide-line text-sm">
            {growth.by_series.map((row) => (
              <li key={row.series} className="flex justify-between gap-2 py-1.5">
                <span className="min-w-0 truncate">{row.series}</span>
                <span className="shrink-0 text-muted">
                  {n(row.average_views)} avg · {row.videos} videos
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
