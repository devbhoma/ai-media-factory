"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { PublishPanel } from "@/components/PublishPanel";
import { Banner, EmptyState, PageHeader, StatusBadge, VIDEO_TYPE_LABELS } from "@/components/Shell";
import { plainError } from "@/lib/labels";
import { ShowChip, ShowFilter, useShow, withShow } from "@/components/ShowFilter";
import { api, Episode, PublishJob } from "@/lib/api";
import { useEpisodeUpdates, usePublishUpdates } from "@/lib/realtime";

import { PublishTabs } from "@/components/ChannelTabs";
function jobTone(status: string): "good" | "warn" | "bad" | "accent" | "neutral" {
  if (status === "uploaded") return "good";
  if (status === "uploading") return "accent";
  if (status === "failed") return "bad";
  return "warn";
}

function privacyDisplay(privacy: string): string {
  if (privacy === "public") return "Public";
  if (privacy === "unlisted") return "Unlisted";
  if (privacy === "scheduled") return "Scheduled";
  return "Private";
}

function PublishingWorkspace() {
  const searchParams = useSearchParams();
  const requestedEpisode = searchParams.get("episode");

  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [jobs, setJobs] = useState<PublishJob[]>([]);
  const [connected, setConnected] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [show] = useShow();
  const load = useCallback(async () => {
    const [rows, jobRows, status] = await Promise.all([
      api<Episode[]>(withShow("/api/episodes?state=approved_for_upload", show)),
      api<PublishJob[]>(withShow("/api/publishing/jobs", show)),
      api<{ connected: boolean }>("/api/youtube/status"),
    ]);
    setEpisodes(rows);
    setJobs(jobRows);
    setConnected(status.connected);
    setSelectedId((prev) => {
      if (requestedEpisode && (rows.some((e) => e.id === requestedEpisode) || jobRows.some((j) => j.episode_id === requestedEpisode))) {
        return requestedEpisode;
      }
      if (prev && (rows.some((e) => e.id === prev) || jobRows.some((j) => j.episode_id === prev))) {
        return prev;
      }
      return rows[0]?.id ?? null;
    });
  }, [requestedEpisode, show]);

  useEffect(() => {
    load()
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load publishing queue"))
      .finally(() => setLoading(false));
  }, [load]);

  usePublishUpdates({
    onStatus: (next) => {
      setJobs((current) =>
        current.map((job) =>
          job.episode_id === next.episode_id
            ? {
                ...job,
                status: next.status,
                progress: next.progress,
                stage: next.stage,
                error: next.error,
                detail: next.detail,
                youtube_video_id: next.youtube_video_id,
                youtube_url: next.youtube_url,
              }
            : job,
        ),
      );
    },
    onCompleted: () => {
      load().catch(() => {});
    },
    onFailed: () => {
      load().catch(() => {});
    },
    onResync: () => {
      load().catch(() => {});
    },
  });

  useEpisodeUpdates({
    onEpisode: () => {
      load().catch(() => {});
    },
  });

  return (
    <div>
      <PublishTabs />
      <PageHeader
        kicker="Publishing"
        title="Uploads"
        subtitle="Publish approved videos directly to YouTube or schedule them for a future date and time."
        action={
          <>
            <ShowFilter />
            <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm hover:border-ink/40" href="/settings">
              {connected ? "YouTube Connected" : "Connect YouTube"}
            </Link>
          </>
        }
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {!loading && !connected ? (
        <Banner>
          Connect your YouTube channel in{" "}
          <Link href="/settings" className="font-semibold underline">
            Settings
          </Link>{" "}
          before uploading.
        </Banner>
      ) : null}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[320px_1fr]">
        {/* Left Sidebar: Queue & Recent Uploads */}
        <div className="min-w-0 space-y-5">
          <section className="desk-card p-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-display text-2xl">Ready to Publish</h2>
              <StatusBadge tone={episodes.length > 0 ? "accent" : "neutral"}>{episodes.length}</StatusBadge>
            </div>
            <div className="mt-3 space-y-2">
              {loading ? (
                <p className="text-sm text-muted">Loading queue…</p>
              ) : episodes.length === 0 ? (
                <div className="rounded-xl border border-dashed border-line p-4 text-center text-xs text-muted">
                  <p className="font-medium text-ink">No episodes waiting</p>
                  <p className="mt-1">Approve a rendered video under Videos to publish it here.</p>
                  <Link className="mt-3 inline-block rounded-full bg-accent px-3.5 py-1.5 text-xs font-semibold text-white" href="/production">
                    Open videos
                  </Link>
                </div>
              ) : (
                episodes.map((ep) => {
                  const active = selectedId === ep.id;
                  return (
                    <button
                      key={ep.id}
                      type="button"
                      onClick={() => setSelectedId(ep.id)}
                      className={`w-full rounded-xl border p-3 text-left transition ${
                        active ? "border-accent bg-accent/10" : "border-line bg-white/60 hover:border-ink/40"
                      }`}
                    >
                      <p className="line-clamp-2 text-sm font-semibold text-ink">{ep.title || "Untitled Short"}</p>
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <StatusBadge>{VIDEO_TYPE_LABELS[ep.video_type || "2d_animated"] || ep.video_type}</StatusBadge>
                        {ep.duration_seconds ? <StatusBadge>{ep.duration_seconds.toFixed(1)}s</StatusBadge> : null}
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </section>

          {/* Publishing History */}
          <section className="desk-card p-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-display text-2xl">History</h2>
              <StatusBadge>{jobs.length}</StatusBadge>
            </div>
            <div className="mt-3 space-y-2.5">
              {jobs.length === 0 ? (
                <p className="text-xs text-muted">Uploaded and scheduled videos will appear here.</p>
              ) : (
                jobs.map((job) => {
                  const ytUrl = job.youtube_url || (job.youtube_video_id ? `https://www.youtube.com/watch?v=${job.youtube_video_id}` : null);
                  return (
                    <article
                      key={job.id}
                      onClick={() => setSelectedId(job.episode_id)}
                      className={`cursor-pointer break-words rounded-xl border p-3 text-xs transition ${
                        selectedId === job.episode_id ? "border-accent bg-accent/5" : "border-line bg-white/60 hover:border-ink/40"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <StatusBadge tone={jobTone(job.status)}>
                          {job.status === "uploaded" ? privacyDisplay(job.privacy) : job.status}
                        </StatusBadge>
                        {job.scheduled_for ? (
                          <span className="text-[11px] text-muted">
                            {new Date(job.scheduled_for).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}
                          </span>
                        ) : null}
                      </div>
                      <p className="mt-1.5 line-clamp-1 text-sm font-semibold text-ink">{job.title || "Episode"}</p><div className="mt-1"><ShowChip show={job.show} /></div>
                      {job.error ? <p className="mt-1 text-bad [overflow-wrap:anywhere]">{plainError(job.error)}</p> : null}
                      {job.detail ? <p className="mt-1 text-warn">{job.detail}</p> : null}
                      {ytUrl ? (
                        <div className="mt-2 flex items-center gap-2">
                          <a
                            href={ytUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            onClick={(e) => e.stopPropagation()}
                            className="font-semibold text-accent underline"
                          >
                            Open on YouTube ↗
                          </a>
                        </div>
                      ) : null}
                    </article>
                  );
                })
              )}
            </div>
          </section>
        </div>

        {/* Right Workspace: Publish Studio Panel */}
        <div>
          {selectedId ? (
            <PublishPanel episodeId={selectedId} connected={connected} onPublished={() => load().catch(() => {})} />
          ) : !loading ? (
            <EmptyState
              title="Select a video to publish"
              description="Choose an upload-approved episode from the queue on the left, or approve a rendered video under Videos."
              action={
                <Link className="rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white" href="/production">
                  Open videos
                </Link>
              }
            />
          ) : null}
        </div>
      </div>
    </div>
  );
}

export default function PublishingPage() {
  return (
    <Suspense fallback={<div className="desk-card p-5 text-sm text-muted">Loading publishing studio…</div>}>
      <PublishingWorkspace />
    </Suspense>
  );
}
