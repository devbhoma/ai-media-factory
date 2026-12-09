"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Banner, EmptyState, PageHeader, PrimaryButton, StatusBadge, VIDEO_TYPE_LABELS, WorkflowBar } from "@/components/Shell";
import { api, Episode } from "@/lib/api";

type Job = {
  id: string;
  episode_id: string;
  status: string;
  privacy: string;
  scheduled_for: string | null;
  youtube_video_id: string | null;
  error: string | null;
  detail: string | null;
};

export default function PublishingPage() {
  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [when, setWhen] = useState("");
  const [error, setError] = useState("");
  const [connected, setConnected] = useState(false);

  async function load() {
    const [rows, jobRows, status] = await Promise.all([
      api<Episode[]>("/api/episodes?state=approved_for_upload"),
      api<Job[]>("/api/publishing/jobs"),
      api<{ connected: boolean }>("/api/youtube/status"),
    ]);
    setEpisodes(rows);
    setJobs(jobRows);
    setConnected(status.connected);
  }

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, []);

  async function publish(episodeId: string, privacy: "private" | "scheduled") {
    setError("");
    try {
      await api(`/api/episodes/${episodeId}/publish`, {
        method: "POST",
        body: JSON.stringify({
          privacy,
          publish_at: privacy === "scheduled" ? new Date(when).toISOString() : null,
        }),
      });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    }
  }

  return (
    <div>
      <PageHeader
        kicker="Step 4 · Distribution"
        title="Publishing"
        subtitle="Review upload-approved episodes and send them to YouTube as Private or Scheduled."
      />
      <WorkflowBar activeStep={4} />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {!connected ? (
        <Banner>Connect the channel in Settings before an upload can leave this machine. Uploads stay private or scheduled.</Banner>
      ) : (
        <Banner tone="good">YouTube is connected. Uploads stay private or scheduled.</Banner>
      )}
      <section className="desk-card mb-4 p-5">
        <h2 className="font-display text-2xl">Ready</h2>
        <label className="mt-3 block text-sm">
          Schedule time
          <input className="field mt-1" type="datetime-local" value={when} onChange={(event) => setWhen(event.target.value)} />
        </label>
        <div className="mt-4 space-y-3">
          {episodes.length === 0 ? (
            <EmptyState
              title="No episodes approved for upload"
              description="Preview and approve a rendered video in Production before uploading."
              action={
                <Link className="rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white" href="/production">
                  Open Production
                </Link>
              }
            />
          ) : null}
          {episodes.map((episode) => (
            <div key={episode.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
              <div>
                <Link className="font-semibold underline" href={`/production/${episode.id}`}>{episode.title}</Link>
                <div className="mt-1 flex gap-1.5">
                  <StatusBadge>{VIDEO_TYPE_LABELS[episode.video_type || "2d_animated"] || episode.video_type}</StatusBadge>
                  {episode.duration_seconds ? <StatusBadge>{episode.duration_seconds.toFixed(1)}s</StatusBadge> : null}
                </div>
              </div>
              <div className="flex gap-2">
                <PrimaryButton onClick={() => publish(episode.id, "private")}>Upload private</PrimaryButton>
                <PrimaryButton onClick={() => publish(episode.id, "scheduled")} disabled={!when}>
                  Schedule
                </PrimaryButton>
              </div>
            </div>
          ))}
        </div>
      </section>
      <section className="space-y-2">
        {jobs.map((job) => (
          <article key={job.id} className="desk-card p-4 text-sm">
            <p className="font-semibold">{job.status} · {job.privacy}</p>
            <p className="text-muted">{job.youtube_video_id || job.error || "Waiting"}</p>
            {job.detail ? <p>{job.detail}</p> : null}
          </article>
        ))}
      </section>
    </div>
  );
}
