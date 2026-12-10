"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { renderLabel } from "@/components/RenderProgress";
import { Banner, EmptyState, PageHeader, StatusBadge, VIDEO_TYPE_LABELS, WorkflowBar } from "@/components/Shell";
import { api, Episode } from "@/lib/api";
import { useEpisodeUpdates } from "@/lib/realtime";

const FILTERS: Array<[string, string]> = [
  ["all", "All"],
  ["script_approved", "Ready to render"],
  ["rendering", "Rendering"],
  ["qc_passed", "Preview ready"],
  ["qc_failed", "Needs attention"],
  ["approved_for_upload", "Approved"],
];

function stateTone(state: string): "good" | "warn" | "bad" | "accent" | "neutral" {
  if (["qc_passed", "approved_for_upload", "uploaded_private", "unlisted", "scheduled", "public"].includes(state)) return "good";
  if (state === "rendering") return "accent";
  if (state === "qc_failed") return "bad";
  return "neutral";
}

export default function ProductionPage() {
  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [filter, setFilter] = useState("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadEpisodes = useCallback(async (signal?: AbortSignal) => {
    try {
      const rows = await api<Episode[]>("/api/episodes", { signal });
      if (signal?.aborted) return;
      setEpisodes(rows);
      setError("");
    } catch (err) {
      if (signal?.aborted) return;
      setError(err instanceof Error ? err.message : "Could not load episodes");
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    loadEpisodes(controller.signal);
    return () => controller.abort();
  }, [loadEpisodes]);

  useEpisodeUpdates({
    onProgress: (payload) => {
      setEpisodes((current) =>
        current.map((ep) =>
          ep.id === payload.episode_id
            ? {
                ...ep,
                state: payload.state,
                render_started_at: payload.render_started_at,
                render_progress: payload.render_progress,
                render_retry_at: payload.render_retry_at,
              }
            : ep,
        ),
      );
    },
    onEpisode: (incoming) => {
      setEpisodes((current) => {
        const idx = current.findIndex((ep) => ep.id === incoming.id);
        if (idx === -1) return [incoming, ...current];
        const next = [...current];
        next[idx] = { ...next[idx], ...incoming };
        return next;
      });
    },
    onResync: () => {
      loadEpisodes();
    },
  });

  const visible = filter === "all" ? episodes : episodes.filter((ep) => ep.state === filter);

  return (
    <div>
      <PageHeader
        kicker="Step 4 · Animation & Rendering"
        title="Production"
        subtitle="Render approved scripts, watch live progress, preview finished videos, and approve for upload."
        action={
          <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm hover:border-ink/40" href="/publishing">
            Go to Publishing →
          </Link>
        }
      />
      <WorkflowBar activeStep={4} />
      {error ? <Banner tone="bad">{error}</Banner> : null}

      <div className="mb-4 flex flex-wrap gap-2">
        {FILTERS.map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setFilter(id)}
            className={`rounded-full border px-3.5 py-1.5 text-xs font-medium transition ${
              filter === id ? "border-ink bg-ink text-white" : "border-line bg-card text-muted hover:border-ink/40"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="space-y-3">
        {loading ? <p role="status" className="text-muted">Loading episodes…</p> : null}
        {!loading && !error && visible.length === 0 ? (
          <EmptyState
            title="No episodes in this view"
            description="Approve a script first to unlock rendering and preview."
            action={
              <Link className="rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white" href="/scripts">
                Open Scripts
              </Link>
            }
          />
        ) : null}
        {visible.map((episode) => (
          <Link
            key={episode.id}
            href={`/production/${episode.id}`}
            className="desk-card flex flex-wrap items-center justify-between gap-3 p-4 transition hover:border-ink/40"
          >
            <div>
              <h2 className="text-xl font-semibold">{episode.title || "Untitled short"}</h2>
              <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
                <StatusBadge>{VIDEO_TYPE_LABELS[episode.video_type || "2d_animated"] || episode.video_type}</StatusBadge>
                {episode.duration_seconds ? <span>{episode.duration_seconds.toFixed(1)}s</span> : null}
                {episode.state === "rendering" && episode.render_progress?.completed != null && episode.render_progress.total != null ? (
                  <span>
                    · {episode.render_progress.completed} of {episode.render_progress.total}{" "}
                    {episode.render_progress.phase === "narration" ? "narration lines" : "scene clips"}
                  </span>
                ) : null}
              </div>
              {episode.error ? <p className="mt-1 text-sm text-bad">{episode.error}</p> : null}
            </div>
            <StatusBadge tone={stateTone(episode.state)}>
              {episode.state === "rendering" ? renderLabel(episode.render_progress) : episode.state.replaceAll("_", " ")}
            </StatusBadge>
          </Link>
        ))}
      </div>
    </div>
  );
}
