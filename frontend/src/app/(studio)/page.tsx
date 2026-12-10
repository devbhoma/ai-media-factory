"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Banner, PageHeader, PrimaryButton, StatusBadge, VIDEO_TYPE_LABELS, WorkflowBar } from "@/components/Shell";
import { api, AutomationRun, Episode, Snapshot } from "@/lib/api";
import { useAutomationUpdates, useRealtimeEvent, useResearchUpdates } from "@/lib/realtime";

type Overview = {
  channel_name: string;
  default_video_type?: string;
  snapshot: Snapshot | null;
  counts: Record<string, number>;
  recent_episodes?: Episode[];
  last_upload: { youtube_video_id: string | null; privacy: string; created_at: string | null } | null;
  month_cost_usd: number;
  last_automation?: AutomationRun | null;
};

const COUNT_CARDS: Array<{ key: string; label: string; href: string; hint: string }> = [
  { key: "new_topics", label: "New topics", href: "/topics?status=new", hint: "Review & accept" },
  { key: "active_topics", label: "Active topics", href: "/topics", hint: "Generate stories" },
  { key: "draft_stories", label: "Stories to review", href: "/stories", hint: "Approve the best" },
  { key: "approved_stories", label: "Approved stories", href: "/stories", hint: "Ready to script" },
  { key: "draft_scripts", label: "Draft scripts", href: "/scripts", hint: "Edit & approve" },
  { key: "ready_to_publish", label: "Ready to publish", href: "/publishing", hint: "Preview passed" },
  { key: "published", label: "Uploaded", href: "/analytics", hint: "Track metrics" },
  { key: "categories", label: "Categories", href: "/categories", hint: "Organise library" },
];

function stateTone(state: string): "good" | "warn" | "bad" | "accent" | "neutral" {
  if (["qc_passed", "approved_for_upload", "uploaded_private", "unlisted", "scheduled", "public"].includes(state)) return "good";
  if (state === "rendering") return "accent";
  if (state === "qc_failed") return "bad";
  return "neutral";
}

export default function OverviewPage() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [running, setRunning] = useState(false);

  const load = useCallback(async () => {
    const next = await api<Overview>("/api/overview");
    setData(next);
    return next;
  }, []);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [load]);

  useResearchUpdates({
    onSnapshot: (snapshot, type) => {
      setData((current) => (current ? { ...current, snapshot } : current));
      if (type !== "research.started") {
        load().catch((err) => setError(err.message));
      }
    },
    onResync: () => {
      load().catch((err) => setError(err.message));
    },
  });

  useRealtimeEvent(
    [
      "script_draft.completed",
      "script.status_changed",
      "render.queued",
      "render.completed",
      "render.failed",
      "episode.state_changed",
      "publish.completed",
      "story_run.completed",
      "story.changed",
    ] as const,
    () => {
      load().catch(() => {});
    },
  );

  useAutomationUpdates({
    onRun: (run) => {
      setData((current) => (current ? { ...current, last_automation: run } : current));
      if (run.status === "completed") load().catch(() => {});
    },
  });

  async function research() {
    setRunning(true);
    setError("");
    try {
      await api("/api/research/runs", { method: "POST" });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Research failed");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div>
      <PageHeader
        kicker="Studio Overview"
        title="Production desk"
        subtitle="Track every video from topic and story to rendering and private YouTube upload."
        action={
          <>
            <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm hover:border-ink/40" href="/topics">
              + Add topic
            </Link>
            <PrimaryButton onClick={research} disabled={running || data?.snapshot?.status === "running"}>
              {data?.snapshot?.status === "running" ? "Researching…" : "Run daily research"}
            </PrimaryButton>
          </>
        }
      />
      <WorkflowBar activeStep={1} />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {data?.snapshot?.warnings?.length ? <Banner>{data.snapshot.warnings.join(" ")}</Banner> : null}
      {data?.snapshot?.error ? <Banner tone="bad">{data.snapshot.error}</Banner> : null}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {COUNT_CARDS.map((card) => (
          <Link
            key={card.key}
            href={card.href}
            className="desk-card block p-5 transition hover:-translate-y-0.5 hover:border-ink/40"
          >
            <p className="text-xs uppercase tracking-[0.16em] text-muted">{card.label}</p>
            <p className="mt-1 font-display text-4xl">{data?.counts[card.key] ?? "–"}</p>
            <p className="mt-2 text-xs text-muted">{card.hint} →</p>
          </Link>
        ))}
      </div>

      <div className="mt-5 grid gap-4 lg:grid-cols-3">
        <section className="desk-card p-5 lg:col-span-2">
          <div className="flex items-center justify-between gap-2">
            <h2 className="font-display text-2xl">Recent episodes</h2>
            <Link className="text-sm underline" href="/production">
              View all production
            </Link>
          </div>
          <div className="mt-3 space-y-2">
            {!data?.recent_episodes?.length ? (
              <p className="text-sm text-muted">No episodes yet. Accept a topic and approve a script to start rendering.</p>
            ) : (
              data.recent_episodes.map((ep) => (
                <Link
                  key={ep.id}
                  href={ep.state === "draft" ? `/scripts/${ep.script_id}` : `/production/${ep.id}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-line bg-card/60 px-4 py-3 text-sm transition hover:border-ink/40"
                >
                  <div>
                    <p className="font-semibold">{ep.title || "Untitled short"}</p>
                    <p className="text-xs text-muted">
                      {VIDEO_TYPE_LABELS[ep.video_type || "2d_animated"] || ep.video_type}
                      {ep.duration_seconds ? ` · ${ep.duration_seconds.toFixed(1)}s` : ""}
                    </p>
                  </div>
                  <StatusBadge tone={stateTone(ep.state)}>{ep.state.replaceAll("_", " ")}</StatusBadge>
                </Link>
              ))
            )}
          </div>
        </section>

        <div className="space-y-4">
          <section className="desk-card p-5">
            <h2 className="font-display text-2xl">Latest research</h2>
            {data?.snapshot ? (
              <p className="mt-2 text-sm text-muted">
                <span className="font-medium text-ink">{data.snapshot.status}</span> · {data.snapshot.topic_count} topics from{" "}
                {data.snapshot.item_count} signals
                {data.snapshot.finished_at ? ` · ${new Date(data.snapshot.finished_at).toLocaleString()}` : ""}
              </p>
            ) : (
              <p className="mt-2 text-sm text-muted">No research run yet. Use the button above to scan feeds.</p>
            )}
          </section>
          <section className="desk-card p-5">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-display text-2xl">Automation</h2>
              <Link className="text-sm underline" href="/automation">Settings</Link>
            </div>
            {data?.last_automation ? (
              <div className="mt-2 text-sm text-muted">
                <p>
                  Last run{" "}
                  <StatusBadge tone={data.last_automation.status === "completed" ? "good" : data.last_automation.status === "failed" ? "bad" : "accent"}>
                    {data.last_automation.status}
                  </StatusBadge>{" "}
                  {data.last_automation.started_at ? new Date(data.last_automation.started_at).toLocaleString() : ""}
                </p>
                {data.last_automation.status === "completed" ? (
                  <p className="mt-1">
                    {data.last_automation.summary.stories_created ?? 0} stories · {data.last_automation.summary.scripts_drafted?.length ?? 0} scripts
                  </p>
                ) : null}
              </div>
            ) : (
              <p className="mt-2 text-sm text-muted">No automation runs yet.</p>
            )}
          </section>
          <section className="desk-card p-5">
            <h2 className="font-display text-2xl">Cost &amp; safety</h2>
            <p className="mt-2 text-sm text-muted">
              Month to date: <span className="font-semibold text-ink">${data?.month_cost_usd.toFixed(4) ?? "0.0000"}</span>
            </p>
            <p className="mt-1 text-sm text-muted">
              Default style:{" "}
              <span className="font-semibold text-ink">
                {VIDEO_TYPE_LABELS[data?.default_video_type || "2d_animated"] || data?.default_video_type}
              </span>
            </p>
            <p className="mt-1 text-sm text-muted">
              Last upload: {data?.last_upload ? `${data.last_upload.privacy} · ${data.last_upload.youtube_video_id}` : "none yet"}
            </p>
            <p className="mt-3 text-xs text-muted">Public auto-publish stays locked off. Every upload requires your approval.</p>
          </section>
        </div>
      </div>
    </div>
  );
}
