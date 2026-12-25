"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Banner, EmptyState, PageHeader, PrimaryButton, StatusBadge, VIDEO_TYPE_LABELS } from "@/components/Shell";
import { ShowChip, ShowFilter, useShow, withShow } from "@/components/ShowFilter";
import { api, ScriptDraftRun, ScriptRecord, Topic, VideoType } from "@/lib/api";
import { episodeStateLabel, episodeStateTone, scriptStatusLabel } from "@/lib/labels";
import { useConnectionStatus, useScriptDraftUpdates } from "@/lib/realtime";

import { WorkTabs } from "@/components/ChannelTabs";
const PHASE_LABELS: Record<string, string> = {
  queued: "Queued",
  preparing: "Preparing the brief",
  using_template: "Building the offline draft",
  writing: "Writing the script",
  checking: "Checking the draft",
  revising: "Revising the draft",
  saving: "Saving the script",
};

function inProgress(run?: ScriptDraftRun) {
  return run?.status === "queued" || run?.status === "running";
}

export default function ScriptsPage() {
  const [scripts, setScripts] = useState<ScriptRecord[]>([]);
  const [accepted, setAccepted] = useState<Topic[]>([]);
  const [runs, setRuns] = useState<ScriptDraftRun[]>([]);
  const [pending, setPending] = useState<string[]>([]);
  const [requestedId, setRequestedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  // Drafts use the configured defaults (channel → category → profile → topic) unless the
  // operator explicitly opens "Override format" and picks something.
  const [override, setOverride] = useState(false);
  const [draftVideoType, setDraftVideoType] = useState<VideoType>("2d_animated");
  const [draftAspect, setDraftAspect] = useState<"9:16" | "16:9" | "1:1">("9:16");
  const [draftSubtitles, setDraftSubtitles] = useState(false);
  const [draftTitle, setDraftTitle] = useState(false);
  const [draftOnScreen, setDraftOnScreen] = useState(false);
  const { status: wsStatus } = useConnectionStatus();
  const hasActiveRuns = runs.some(inProgress);
  const progressError =
    hasActiveRuns && (wsStatus === "reconnecting" || wsStatus === "disconnected")
      ? "Live connection interrupted. Reconnecting…"
      : "";

  const [show] = useShow();
  const loadContent = useCallback(async (signal?: AbortSignal) => {
    const [scriptRows, topicRows] = await Promise.all([
      api<ScriptRecord[]>(withShow("/api/scripts", show), { signal }),
      api<Topic[]>(withShow("/api/topics?status=accepted&limit=100", show), { signal }),
    ]);
    setScripts(scriptRows);
    setAccepted(topicRows);
  }, [show]);

  const syncAll = useCallback(async (signal?: AbortSignal) => {
    const [, latest] = await Promise.all([
      loadContent(signal),
      api<ScriptDraftRun[]>("/api/script-drafts", { signal }),
    ]);
    setRuns(latest.filter((run) => !run.story_id));
  }, [loadContent]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    syncAll(signal)
      .catch((err) => { if (!signal.aborted) setError(err.message); })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [syncAll]);

  useScriptDraftUpdates({
    onRun: (incoming) => {
      if (incoming.story_id) return; // story-scoped drafts are tracked in the Stories library
      setRuns((current) => {
        const existing = current.find((item) => item.id === incoming.id);
        if (existing && Date.parse(incoming.updated_at) < Date.parse(existing.updated_at)) {
          return current;
        }
        return [incoming, ...current.filter((item) => item.topic_id !== incoming.topic_id)];
      });
    },
    onCompleted: () => {
      loadContent().catch(() => {});
    },
    onScriptStatus: () => {
      loadContent().catch(() => {});
    },
    onResync: () => {
      syncAll().catch(() => {});
    },
  });

  async function draft(topicId: string) {
    setPending((current) => [...current, topicId]);
    setError("");
    try {
      const run = await api<ScriptDraftRun>(`/api/topics/${topicId}/script-drafts`, {
        method: "POST",
        body: JSON.stringify(
          override
            ? {
                video_type: draftVideoType,
                render_config: {
                  video_type: draftVideoType,
                  aspect_ratio: draftAspect,
                  show_subtitles: draftSubtitles,
                  show_title: draftTitle,
                  show_on_screen_text: draftOnScreen,
                },
              }
            : {},
        ),
      });
      setRuns((current) => [run, ...current.filter((item) => item.topic_id !== topicId)]);
      setRequestedId(run.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not queue the draft");
    } finally {
      setPending((current) => current.filter((id) => id !== topicId));
    }
  }

  const ready = runs.find((run) => run.id === requestedId && run.status === "completed");
  const runFor = new Map(runs.map((run) => [run.topic_id, run]));

  return (
    <div>
      <WorkTabs />
      <PageHeader
        kicker="All work"
        title="Scripts"
        subtitle="Draft scripts from accepted ideas, then open any draft to configure video type, render settings, and beats."
        action={<ShowFilter />}
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {progressError ? <Banner>{progressError}</Banner> : null}
      {ready?.script_id ? (
        <Banner tone="good">
          <span role="status">Draft ready. </span>
          <Link className="font-semibold underline" href={`/scripts/${ready.script_id}`}>Open draft</Link>
        </Banner>
      ) : null}
      <section className="desk-card mb-4 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-display text-2xl">Accepted ideas waiting for a draft</h2>
          <StatusBadge tone="accent">{override ? VIDEO_TYPE_LABELS[draftVideoType] || draftVideoType : "Configured format"}</StatusBadge>
        </div>
        <details
          className="mt-3 rounded-2xl border border-line bg-card/50 p-3"
          open={override}
          onToggle={(e) => setOverride((e.currentTarget as HTMLDetailsElement).open)}
        >
          <summary className="cursor-pointer text-sm font-medium">
            Override format <span className="text-xs font-normal text-muted">(otherwise each idea&apos;s configured format is used)</span>
          </summary>
        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <label className="block text-xs uppercase tracking-wide text-muted">
            Video Type (chosen before scripting)
            <select
              className="field mt-1 text-sm normal-case"
              value={draftVideoType}
              onChange={(e) => setDraftVideoType(e.target.value as VideoType)}
            >
              <option value="2d_animated">Full 2D Animated</option>
              <option value="3d_animated">Full 3D Animated</option>
              <option value="block_world">Block World 3D</option>
              <option value="cartoon">Cartoon-Style Animated</option>
              <option value="image_to_video">Image-to-Video Animation</option>
              <option value="motion_graphics">Motion Graphics</option>
              <option value="image_based">Basic Image-Based</option>
              <option value="hybrid">Hybrid (Multi-Engine)</option>
              <option value="auto">Auto (AI picks format)</option>
            </select>
          </label>
          <label className="block text-xs uppercase tracking-wide text-muted">
            Aspect Ratio
            <select
              className="field mt-1 text-sm normal-case"
              value={draftAspect}
              onChange={(e) => setDraftAspect(e.target.value as "9:16" | "16:9" | "1:1")}
            >
              <option value="9:16">9:16 Vertical</option>
              <option value="16:9">16:9 Landscape</option>
              <option value="1:1">1:1 Square</option>
            </select>
          </label>
          <div className="flex flex-col justify-center text-xs">
            <span className="uppercase tracking-wide text-muted">Optional Text Overlays</span>
            <div className="mt-1 flex flex-wrap gap-3 text-sm">
              <label className="flex items-center gap-1">
                <input type="checkbox" checked={draftSubtitles} onChange={(e) => setDraftSubtitles(e.target.checked)} />
                Subtitles
              </label>
              <label className="flex items-center gap-1">
                <input type="checkbox" checked={draftTitle} onChange={(e) => setDraftTitle(e.target.checked)} />
                Title
              </label>
              <label className="flex items-center gap-1">
                <input type="checkbox" checked={draftOnScreen} onChange={(e) => setDraftOnScreen(e.target.checked)} />
                On-screen
              </label>
            </div>
          </div>
        </div>
        </details>
        <div className="mt-3 space-y-2">
          {loading ? <p role="status" className="text-sm text-muted">Loading ideas and drafts…</p> : null}
          {!loading && accepted.length === 0 ? (
            <p className="text-sm text-muted">Accept an idea to start a draft. <Link className="underline" href="/topics">View ideas</Link></p>
          ) : null}
          {accepted.map((topic) => {
            const run = runFor.get(topic.id);
            const submitted = pending.includes(topic.id);
            const busy = submitted || inProgress(run);
            const elapsed = run ? Math.max(0, Math.floor((Date.now() - Date.parse(run.created_at)) / 1000)) : 0;
            return (
              <div key={topic.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line py-3">
                <div>
                  <p>{topic.title}</p>
                  {busy ? (
                    <p className="mt-1 text-sm text-muted" role="status">
                      {submitted ? "Starting draft…" : PHASE_LABELS[run?.phase || ""] || "Drafting"}
                      {!submitted && elapsed > 0 ? <span aria-hidden="true"> · {elapsed}s elapsed</span> : null}
                    </p>
                  ) : null}
                  {run?.status === "failed" && !busy ? <p role="alert" className="mt-1 text-sm text-bad">{run.error}</p> : null}
                </div>
                {run?.status === "completed" && run.script_id ? (
                  <Link className="text-sm font-semibold underline" href={`/scripts/${run.script_id}`}>Open draft</Link>
                ) : (
                  <PrimaryButton onClick={() => draft(topic.id)} disabled={busy || loading} aria-busy={busy} className="flex items-center gap-2">
                    {busy ? <span aria-hidden="true" className="h-3 w-3 rounded-full border-2 border-white/50 border-t-white motion-safe:animate-spin" /> : null}
                    {busy ? "Drafting…" : run?.status === "failed" ? "Retry draft" : "Draft script"}
                  </PrimaryButton>
                )}
              </div>
            );
          })}
        </div>
      </section>
      {!loading && scripts.length === 0 ? (
        <EmptyState
          title="No scripts drafted yet"
          description="Draft a script from an accepted idea above to open the storyboard & render config editor."
          action={<Link className="btn-primary text-sm" href="/topics">Browse ideas →</Link>}
        />
      ) : (
        <div className="space-y-3">
          {scripts.map((script) => (
            <Link key={script.id} href={`/scripts/${script.id}`} className="desk-card flex flex-wrap items-center justify-between gap-3 p-4 hover:border-accent/40 transition-colors">
              <div>
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  <StatusBadge tone={script.status === "approved" ? "good" : script.status === "rejected" ? "bad" : "neutral"}>{scriptStatusLabel(script.status)}</StatusBadge>
                  {script.episode_state ? <StatusBadge tone={episodeStateTone(script.episode_state)}>{episodeStateLabel(script.episode_state)}</StatusBadge> : null}
                  {script.payload?.video_type ? (
                    <span className="rounded-full bg-surface-muted px-2 py-0.5 text-[11px] font-medium text-muted">
                      {VIDEO_TYPE_LABELS[script.payload.video_type] || script.payload.video_type}
                    </span>
                  ) : null}
                </div>
                <div className="flex flex-wrap items-center gap-2"><h2 className="text-xl font-semibold">{script.title}</h2><ShowChip show={script.show} /></div>
              </div>
              <span className="text-sm font-medium text-accent">Edit storyboard →</span>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
