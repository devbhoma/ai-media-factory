"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { PublishPanel } from "@/components/PublishPanel";
import { SocialPanel } from "@/components/SocialPanel";
import { RenderProgress } from "@/components/RenderProgress";
import { ReviewChecklist } from "@/components/ReviewChecklist";
import { playsOnYouTube, YouTubePlayer } from "@/components/YouTubePlayer";
import { useConfirm } from "@/components/ConfirmDialog";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge, VIDEO_TYPE_LABELS } from "@/components/Shell";
import { EpisodeRail } from "@/components/EpisodeRail";
import { api, discardEpisode, Episode, mediaBlob, SceneRenderRow } from "@/lib/api";
import { episodeStateLabel } from "@/lib/labels";
import { useConnectionStatus, useEpisodeUpdates } from "@/lib/realtime";


type SceneAlignment = {
  scene_index: number;
  entities_expected?: string[];
  entities_present?: string[];
  script_issues?: string[];
};

type AlignmentSummary = {
  passed?: boolean;
  average_score?: number;
  script_average_score?: number;
  scenes?: SceneAlignment[];
};

const entityName = (kind: string) => kind.replace(/_/g, " ");

function SceneEntities({ report }: { report?: SceneAlignment }) {
  if (!report?.entities_expected?.length) return null;
  const present = new Set(report.entities_present ?? []);
  return (
    <div className="mt-1 flex flex-wrap gap-1" aria-label="Story objects in this scene">
      {report.entities_expected.map((kind) => (
        <span
          key={kind}
          className={`rounded-full border px-1.5 py-0.5 text-[10px] ${present.has(kind) ? "border-good/40 text-good" : "border-bad/40 text-bad"}`}
          title={present.has(kind) ? "Shown in the scene" : "Mentioned in the script but not shown"}
        >
          {entityName(kind)}
        </span>
      ))}
    </div>
  );
}

export default function ProductionDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [episode, setEpisode] = useState<Episode | null>(null);
  const [scenes, setScenes] = useState<SceneRenderRow[]>([]);
  const [youtubeConnected, setYoutubeConnected] = useState(false);
  const [videoUrl, setVideoUrl] = useState("");
  const [error, setError] = useState("");
  const [previewError, setPreviewError] = useState("");
  const [starting, setStarting] = useState(false);
  const [now, setNow] = useState(Date.now);
  const [confirm, confirmDialog] = useConfirm();
  const { status: wsStatus } = useConnectionStatus();
  const rendering = episode?.state === "rendering";
  const progressError = Boolean(rendering && (wsStatus === "reconnecting" || wsStatus === "disconnected"));
  const previewRender = episode?.render_started_at;
  const onYouTube = Boolean(episode && playsOnYouTube(episode));
  // Public videos play from YouTube; the local copy is only needed until then (and may be cleaned up).
  const hasPreview = episode?.has_video && !rendering && !starting && !onYouTube;
  const stalled = Boolean(rendering && episode.render_retry_at && now >= Date.parse(episode.render_retry_at));

  const syncEpisode = useCallback(async (signal?: AbortSignal) => {
    const row = await api<Episode>(`/api/episodes/${id}`, { signal });
    if (signal?.aborted) return;
    setEpisode(row);
    if (row.state !== "rendering") {
      api<SceneRenderRow[]>(`/api/episodes/${id}/scenes`, { signal }).then(setScenes).catch(() => {});
    }
  }, [id]);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      api<Episode>(`/api/episodes/${id}`, { signal: controller.signal }),
      api<SceneRenderRow[]>(`/api/episodes/${id}/scenes`, { signal: controller.signal }).catch(() => []),
      api<{ connected: boolean }>("/api/youtube/status", { signal: controller.signal }).catch(() => ({ connected: false })),
    ])
      .then(([ep, sc, yt]) => {
        if (controller.signal.aborted) return;
        setEpisode(ep);
        setScenes(sc);
        setYoutubeConnected(yt.connected);
      })
      .catch((err) => {
        if (!controller.signal.aborted) setError(err.message);
      });
    return () => controller.abort();
  }, [id]);

  // Local 1s UI clock for elapsed time and stall retry countdown (no network polling).
  useEffect(() => {
    if (!rendering) return;
    const clock = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(clock);
  }, [rendering, previewRender]);

  useEpisodeUpdates({
    episodeId: id,
    onProgress: (payload) => {
      setEpisode((current) =>
        current
          ? {
              ...current,
              state: payload.state,
              render_started_at: payload.render_started_at,
              render_progress: payload.render_progress,
              render_retry_at: payload.render_retry_at,
            }
          : current,
      );
      setNow(Date.now());
    },
    onEpisode: (incoming, type) => {
      setEpisode((current) => (current ? { ...current, ...incoming } : incoming));
      setNow(Date.now());
      if (type === "render.completed" || type === "render.failed") {
        api<SceneRenderRow[]>(`/api/episodes/${id}/scenes`).then(setScenes).catch(() => {});
      }
    },
    onResync: () => {
      syncEpisode().catch(() => {});
    },
  });

  useEffect(() => {
    setVideoUrl("");
    setPreviewError("");
    if (!hasPreview) return;
    const controller = new AbortController();
    let url = "";
    mediaBlob(id, "video", controller.signal)
      .then((blob) => {
        if (controller.signal.aborted) return;
        url = URL.createObjectURL(blob);
        setVideoUrl(url);
      })
      .catch(() => {
        if (!controller.signal.aborted) setPreviewError("Could not load the finished preview. Reload this page to try again.");
      });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, hasPreview, previewRender]);

  async function render() {
    if (!episode || starting) return;
    setStarting(true);
    setError("");
    try {
      const row = await api<Episode>(`/api/scripts/${episode.script_id}/render`, { method: "POST" });
      setEpisode(row);
      setNow(Date.now());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Render failed");
    } finally {
      setStarting(false);
    }
  }

  async function approveUpload() {
    if (!episode) return;
    setError("");
    try {
      setEpisode(await api<Episode>(`/api/episodes/${episode.id}/approve-upload`, { method: "POST" }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed");
    }
  }

  async function discard() {
    if (!episode) return;
    const ok = await confirm({
      title: "Discard this video?",
      message: "Its script and story are closed, so the idea can get a new story. This can't be undone.",
      confirmLabel: "Discard",
      tone: "danger",
    });
    if (!ok) return;
    setError("");
    try {
      await discardEpisode(episode.id);
      setEpisode(await api<Episode>(`/api/episodes/${episode.id}`));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not discard");
    }
  }

  async function downloadSubtitles() {
    if (!episode) return;
    setError("");
    try {
      const url = URL.createObjectURL(await mediaBlob(episode.id, "captions"));
      const link = document.createElement("a");
      link.href = url;
      link.download = `${episode.id}.srt`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not download subtitles");
    }
  }

  if (!episode) return error ? <Banner tone="bad">{error}</Banner> : <p role="status">Loading production…</p>;
  const alignment = (episode.qc_report as { scene_alignment?: AlignmentSummary } | null)?.scene_alignment;
  const failure = episode.qc_report?.failures?.length ? episode.qc_report.failures : episode.error ? [episode.error] : [];
  const canRender = stalled || ["script_approved", "qc_failed", "qc_passed", "approved_for_upload"].includes(episode.state);
  const showPublishPanel = ["approved_for_upload", "uploaded_private", "unlisted", "scheduled", "public"].includes(episode.state);
  const rc = (episode.render_config || {}) as Record<string, unknown>;
  const canDiscard = ["script_approved", "qc_failed", "qc_passed", "approved_for_upload"].includes(episode.state);

  return (
    <div>
      <EpisodeRail kind="episode" id={id} active="video" />
      <PageHeader
        kicker={`Video · ${episodeStateLabel(episode.state)}`}
        title={episode.title || "Short"}
        action={
          episode.state === "approved_for_upload" ? (
            <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm font-medium hover:border-ink/40" href={`/publishing?episode=${episode.id}`}>
              Open Uploads →
            </Link>
          ) : null
        }
      />
      {confirmDialog}
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {progressError && rendering ? <Banner>Could not refresh render progress. Reconnecting…</Banner> : null}
      {starting ? <Banner><span role="status">Starting render…</span></Banner> : null}
      {rendering ? <RenderProgress episode={episode} now={now} stalled={stalled} /> : null}
      {!rendering && !starting && failure.length ? (
        <Banner tone="bad">
          <ul className="list-disc pl-5">{failure.map((message) => <li key={message}>{message}</li>)}</ul>
        </Banner>
      ) : null}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[320px_1fr]">
        <div className="desk-card overflow-hidden bg-ink">
          {onYouTube && episode.youtube_video_id && !rendering && !starting ? (
            <YouTubePlayer className="p-2 text-[#d7cbb8]" videoId={episode.youtube_video_id} />
          ) : hasPreview && videoUrl ? (
            <video className="aspect-[9/16] w-full" controls src={videoUrl} />
          ) : (
            <div className="grid aspect-[9/16] place-items-center p-4 text-center text-sm text-[#d7cbb8]">
              {previewError || (rendering || starting ? "The preview will appear here after rendering." : hasPreview ? "Loading preview…" : episode.video_cleared ? (episode.youtube_video_id ? "Removed from this computer to save space. Watch it on YouTube or in the Google Drive backup." : "Removed from this computer after it was rejected.") : "No preview yet")}
            </div>
          )}
        </div>

        <div className="space-y-4">
          <section className="desk-card p-5">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge tone="accent">{VIDEO_TYPE_LABELS[episode.video_type || "2d_animated"] || episode.video_type}</StatusBadge>
              <StatusBadge>{String(rc.aspect_ratio || "9:16")} · {String(rc.fps || 30)}fps</StatusBadge>
              <StatusBadge>{!rendering && episode.duration_seconds ? `${episode.duration_seconds.toFixed(1)}s` : "Duration pending"}</StatusBadge>
            </div>
            <div className="mt-4 flex flex-wrap gap-2">
              {canRender ? (
                <PrimaryButton onClick={render} disabled={starting}>
                  {starting ? "Starting…" : stalled || episode.state === "qc_failed" ? "Retry render" : episode.has_video ? "Re-render video" : "Render video"}
                </PrimaryButton>
              ) : null}
              {episode.state === "qc_passed" && !starting ? (
                <PrimaryButton onClick={approveUpload}>Approve for upload →</PrimaryButton>
              ) : null}
              <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm" href={`/scripts/${episode.script_id}`}>
                Edit script &amp; storyboard
              </Link>
              {episode.has_captions && !rendering && !starting ? <GhostButton onClick={downloadSubtitles}>Download SRT</GhostButton> : null}
              {canDiscard && !rendering && !starting ? (
                <button type="button" className="rounded-full px-3 py-2 text-sm text-bad hover:underline" onClick={discard}>Discard</button>
              ) : null}
            </div>
          </section>

          {episode.has_video && !rendering && !starting ? (
            <ReviewChecklist episodeId={episode.id} version={`${episode.state}:${episode.render_started_at || ""}`} />
          ) : null}

          {showPublishPanel ? (
            <PublishPanel
              episodeId={episode.id}
              connected={youtubeConnected}
              onPublished={() => {
                api<Episode>(`/api/episodes/${episode.id}`)
                  .then(setEpisode)
                  .catch(() => {});
              }}
            />
          ) : null}
          {showPublishPanel ? <SocialPanel episodeId={episode.id} /> : null}

          <section className="desk-card p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-display text-2xl">Rendered scenes &amp; story alignment</h2>
              {episode.qc_report && (episode.qc_report as Record<string, unknown>).scene_alignment ? (
                <StatusBadge
                  tone={((episode.qc_report as Record<string, Record<string, unknown>>).scene_alignment.passed ? "good" : "bad")}
                >
                  Alignment {String((episode.qc_report as Record<string, Record<string, unknown>>).scene_alignment.average_score ?? 100)}%
                </StatusBadge>
              ) : null}
            </div>
            {alignment && alignment.script_average_score !== undefined && alignment.script_average_score < (alignment.average_score ?? 100) ? (
              <p className="mt-1 text-xs text-muted">
                The script alone mapped {alignment.script_average_score}% of what it describes; the scene director filled in the rest before rendering.
              </p>
            ) : null}
            {scenes.length === 0 ? (
              <p className="mt-2 text-sm text-muted">Scene-level engine &amp; QC details will appear here after rendering.</p>
            ) : (
              <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                {scenes.map((row) => (
                  <div key={row.scene_index} className="flex items-start justify-between gap-2 rounded-xl border border-line bg-card/60 px-3 py-2 text-xs">
                    <div>
                      <p className="font-semibold">
                        Beat {row.scene_index + 1}
                        {row.attempts > 1 ? <span className="ml-1.5 text-muted">({row.attempts} attempts)</span> : null}
                      </p>
                      <p className="text-muted">Engine: {row.engine} · ${row.cost_usd.toFixed(3)}</p>
                      {row.qc_notes ? <p className="mt-0.5 text-[11px] text-muted">{row.qc_notes}</p> : null}
                      <SceneEntities report={alignment?.scenes?.find((r) => r.scene_index === row.scene_index)} />
                    </div>
                    <StatusBadge tone={row.qc_passed === false ? "bad" : "good"}>
                      {row.status}
                    </StatusBadge>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
