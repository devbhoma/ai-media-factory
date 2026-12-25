"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useConfirm } from "@/components/ConfirmDialog";
import { Banner, EmptyState, GhostButton, PrimaryButton, StatusBadge } from "@/components/Shell";
import { CategoryPicker, DraftStatusLine, flagLabel, PredictionBadge, STAGE_LABELS, StoryStatusBadges, useCategories } from "@/components/content";
import { ShowChip, useShow } from "@/components/ShowFilter";
import { api, approveStory, ScriptDraftRun, Story, StoryStage, withReviewOverride } from "@/lib/api";
import { useScriptDraftUpdates, useStoryUpdates } from "@/lib/realtime";

type BulkAction = "approve" | "reject" | "archive" | "restore" | "script";

const BULK_LABELS: Record<BulkAction, string> = {
  approve: "Approve",
  reject: "Reject",
  archive: "Archive",
  restore: "Restore",
  script: "Draft scripts",
};

export async function storyAction(story: Story, action: "approve" | "reject" | "archive" | "restore") {
  if (action === "approve") {
    return withReviewOverride((accept) =>
      api<Story>(`/api/stories/${story.id}/approve${accept ? "?accept_review=true" : ""}`, { method: "POST" }));
  }
  return api<Story>(`/api/stories/${story.id}/${action}`, { method: "POST" });
}

/** Reflect a script-draft run on its story right away, before the list reloads. */
export function withDraft(story: Story, run: ScriptDraftRun): Story {
  const active = run.status === "queued" || run.status === "running";
  const stage = active
    ? "scripting"
    : run.status === "failed" && ["not_scripted", "scripting", "script_failed", "script_rejected"].includes(story.production.stage)
      ? "script_failed"
      : story.production.stage;
  return {
    ...story,
    production: {
      ...story.production,
      stage,
      draft: { id: run.id, status: run.status, phase: run.phase, error: run.error, created_at: run.created_at, updated_at: run.updated_at },
    },
  };
}

/** "EN suggested" when the story generator recommends English over the default Hindi. */
export function LanguageSuggestionBadge({ story }: { story: Story }) {
  if (story.config_overrides?.language !== "en") return null;
  const reason = story.score_breakdown?.language_suggestion?.reason;
  return (
    <span title={reason ? `English suggested: ${reason}` : "English suggested for this story"} className="cursor-help">
      <StatusBadge tone="accent">EN suggested</StatusBadge>
    </span>
  );
}

const DESTRUCTIVE: Partial<Record<BulkAction | "reject" | "archive", { title: string; confirmLabel: string; message: string }>> = {
  reject: { title: "Reject", confirmLabel: "Reject", message: "Rejected stories won't be scripted. You can restore them later." },
  archive: { title: "Archive", confirmLabel: "Archive", message: "Archived stories are hidden from the library. You can restore them later." },
};

export async function draftStoryScript(storyId: string) {
  return api<ScriptDraftRun>(`/api/stories/${storyId}/scripts`, { method: "POST", body: JSON.stringify({}) });
}

/** Story library with filters, multi-select and bulk actions. Pass topicId to scope it to one topic. */
export function StoryList({
  topicId,
  onChanged,
  initialStatus = "",
  initialStage = "",
}: {
  topicId?: string;
  onChanged?: () => void;
  initialStatus?: string;
  initialStage?: string;
}) {
  const { categories } = useCategories();
  const [confirm, confirmDialog] = useConfirm();
  const [stories, setStories] = useState<Story[]>([]);
  const [status, setStatus] = useState(initialStatus);
  const [stage, setStage] = useState(initialStage);
  const [categoryId, setCategoryId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);

  const [show] = useShow();
  const load = useCallback(async () => {
    const params = new URLSearchParams({ limit: "300" });
    if (topicId) params.set("topic_id", topicId);
    else if (show) params.set("series_id", show);
    if (status) params.set("status", status);
    if (stage) params.set("stage", stage);
    if (categoryId && !topicId) params.set("category_id", categoryId);
    if (query.trim()) params.set("q", query.trim());
    const rows = await api<Story[]>(`/api/stories?${params.toString()}`);
    setStories(rows);
    setSelected((current) => current.filter((id) => rows.some((row) => row.id === id)));
  }, [topicId, status, stage, categoryId, query, show]);

  useEffect(() => {
    const timer = setTimeout(() => {
      load().catch((err) => setError(err.message)).finally(() => setLoading(false));
    }, 200);
    return () => clearTimeout(timer);
  }, [load]);

  useStoryUpdates({
    topicId,
    onRun: (run) => {
      if (run.status === "completed" || run.status === "partial" || run.status === "failed") load().catch(() => {});
    },
    onStory: () => load().catch(() => {}),
    onResync: () => load().catch(() => {}),
  });

  useScriptDraftUpdates({
    onRun: (run) => {
      if (!run.story_id) return;
      setStories((list) => list.map((story) => (story.id === run.story_id ? withDraft(story, run) : story)));
      if (run.status === "completed" || run.status === "failed") load().catch(() => {});
    },
  });

  // Fallback when the live connection is down: refresh while any script draft is in progress.
  const drafting = stories.some((story) => story.production.stage === "scripting");
  useEffect(() => {
    if (!drafting) return;
    const timer = setInterval(() => load().catch(() => {}), 6000);
    return () => clearInterval(timer);
  }, [drafting, load]);

  const allSelected = stories.length > 0 && selected.length === stories.length;
  const counts = useMemo(() => {
    const out: Record<string, number> = {};
    stories.forEach((story) => {
      out[story.status] = (out[story.status] || 0) + 1;
    });
    return out;
  }, [stories]);

  async function bulk(action: BulkAction) {
    if (!selected.length) return;
    const danger = DESTRUCTIVE[action];
    if (danger) {
      const ok = await confirm({
        title: `${danger.title} ${selected.length} stor${selected.length === 1 ? "y" : "ies"}?`,
        message: danger.message,
        confirmLabel: danger.confirmLabel,
        tone: "danger",
      });
      if (!ok) return;
    }
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await api<{ results: Array<{ id: string; ok: boolean; error?: string }> }>("/api/stories/bulk", {
        method: "POST",
        body: JSON.stringify({ ids: selected, action }),
      });
      const failed = result.results.filter((item) => !item.ok);
      const done = result.results.length - failed.length;
      setMessage(`${BULK_LABELS[action]}: ${done} done${failed.length ? `, ${failed.length} skipped` : ""}.`);
      if (failed.length) setError(Array.from(new Set(failed.map((item) => item.error))).join(" "));
      setSelected([]);
      await load();
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bulk action failed");
    } finally {
      setBusy(false);
    }
  }

  async function single(story: Story, action: "approve" | "approve_draft" | "reject" | "archive" | "restore" | "script") {
    const danger = action === "reject" || action === "archive" ? DESTRUCTIVE[action] : undefined;
    if (danger) {
      const ok = await confirm({ title: `${danger.title} “${story.title}”?`, message: danger.message, confirmLabel: danger.confirmLabel, tone: "danger" });
      if (!ok) return;
    }
    setError("");
    setMessage("");
    try {
      if (action === "approve_draft") {
        await approveStory(story.id, true);
        setMessage(`Approved “${story.title}”. Drafting its script.`);
      } else if (action === "script") {
        const run = await draftStoryScript(story.id);
        setStories((list) => list.map((item) => (item.id === story.id ? withDraft(item, run) : item)));
        setMessage(`Drafting a script for “${story.title}”. Progress shows on the story.`);
        return;
      } else {
        await storyAction(story, action);
      }
      await load();
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    }
  }

  return (
    <div>
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}
      <div className="desk-card mb-3 grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <label className="block text-xs uppercase tracking-wide text-muted">
          Search
          <input className="field mt-1 text-sm normal-case" placeholder="Title, hook, summary…" value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
        <label className="block text-xs uppercase tracking-wide text-muted">
          Review status
          <select className="field mt-1 text-sm normal-case" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All but archived</option>
            <option value="draft">Waiting for review</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
            <option value="archived">Archived</option>
          </select>
        </label>
        <label className="block text-xs uppercase tracking-wide text-muted">
          Production stage
          <select className="field mt-1 text-sm normal-case" value={stage} onChange={(e) => setStage(e.target.value)}>
            <option value="">Any stage</option>
            {(Object.keys(STAGE_LABELS) as StoryStage[]).map((key) => (
              <option key={key} value={key}>{STAGE_LABELS[key]}</option>
            ))}
          </select>
        </label>
        {!topicId ? (
          <div className="text-xs uppercase tracking-wide text-muted">
            Category
            <div className="mt-1 normal-case tracking-normal">
              <CategoryPicker categories={categories} value={categoryId} onChange={setCategoryId} />
            </div>
          </div>
        ) : null}
      </div>

      <div className="sticky top-0 z-10 mb-3 flex flex-wrap items-center gap-2 rounded-2xl border border-line bg-paper/95 px-3 py-2 text-sm backdrop-blur">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={allSelected} onChange={(e) => setSelected(e.target.checked ? stories.map((row) => row.id) : [])} />
          {selected.length ? `${selected.length} selected` : `${stories.length} stories`}
        </label>
        <span className="text-xs text-muted">
          {counts.draft || 0} to review · {counts.approved || 0} approved · {counts.rejected || 0} rejected
        </span>
        <div className="ml-auto flex flex-wrap gap-1.5">
          {(["approve", "script", "reject", "archive", "restore"] as BulkAction[]).map((action) => (
            <GhostButton key={action} className="px-3 py-1.5 text-xs" disabled={!selected.length || busy} onClick={() => bulk(action)}>
              {BULK_LABELS[action]}
            </GhostButton>
          ))}
        </div>
      </div>

      {loading ? <p className="text-sm text-muted">Loading stories…</p> : null}
      {!loading && stories.length === 0 ? (
        <EmptyState
          title="No stories here yet"
          description={topicId ? "Generate stories from this idea, or write one yourself." : "Stories appear here once you make one from an idea."}
        />
      ) : null}

      <div className="space-y-2">
        {stories.map((story) => (
          <article key={story.id} className={`desk-card grid gap-3 p-4 sm:grid-cols-[24px_1fr_auto] ${selected.includes(story.id) ? "border-accent" : ""}`}>
            <input
              type="checkbox"
              className="mt-1.5"
              checked={selected.includes(story.id)}
              onChange={(e) => setSelected((list) => (e.target.checked ? [...list, story.id] : list.filter((id) => id !== story.id)))}
            />
            <div className="min-w-0">
              {!topicId && story.topic_title ? (
                <Link href={`/topics/${story.topic_id}`} className="text-[11px] uppercase tracking-wide text-muted hover:underline">
                  {story.topic_title}
                </Link>
              ) : null}
              <Link href={`/stories/${story.id}`} className="block text-base font-semibold leading-snug hover:underline">
                {story.title}
              </Link>
              {story.show ? <div className="mt-1"><ShowChip show={story.show} /></div> : null}
              {story.hook ? <p className="mt-0.5 text-sm italic text-ink/80">“{story.hook}”</p> : null}
              {story.summary ? <p className="mt-1 line-clamp-2 text-sm text-muted">{story.summary}</p> : null}
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                <StoryStatusBadges story={story} />
                <LanguageSuggestionBadge story={story} />
                {story.source === "ai" ? <PredictionBadge value={story.predicted_engagement} /> : null}
                <span className="text-xs text-muted" title="How different this story is from others under the idea">
                  Originality {Math.round((story.originality_score || 0) * 100)}%
                </span>
                {story.characters.length ? (
                  <span className="text-xs text-muted">· {story.characters.map((c) => c.name).join(", ")}</span>
                ) : null}
              </div>
              <DraftStatusLine draft={story.production.draft}
                onRetry={story.production.stage === "script_failed" ? () => single(story, "script") : undefined} />
              {story.quality_flags.length ? (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {story.quality_flags.map((flag) => (
                    <span key={flag} className="rounded-full border border-warn/30 bg-[#fff6e8] px-2 py-0.5 text-[11px] text-warn">
                      {flagLabel(flag)}
                    </span>
                  ))}
                </div>
              ) : null}
            </div>
            <div className="flex flex-wrap items-start gap-1.5 sm:max-w-[220px] sm:justify-end">
              {story.status === "draft" ? (
                <>
                  <PrimaryButton className="px-3 py-1.5 text-xs" onClick={() => single(story, "approve_draft")}>Approve &amp; draft script</PrimaryButton>
                  <GhostButton className="px-3 py-1.5 text-xs" onClick={() => single(story, "approve")}>Approve only</GhostButton>
                  <GhostButton className="px-3 py-1.5 text-xs" onClick={() => single(story, "reject")}>Reject</GhostButton>
                </>
              ) : null}
              {story.status === "approved" && story.production.stage === "not_scripted" ? (
                <PrimaryButton className="px-3 py-1.5 text-xs" onClick={() => single(story, "script")}>Draft script</PrimaryButton>
              ) : null}
              {story.status === "approved" && story.production.stage === "script_failed" ? (
                <PrimaryButton className="px-3 py-1.5 text-xs" onClick={() => single(story, "script")}>Retry script</PrimaryButton>
              ) : null}
              {story.production.script_id ? (
                <Link className="rounded-full border border-line bg-card px-3 py-1.5 text-xs hover:border-ink/40" href={`/scripts/${story.production.script_id}`}>
                  Script{story.production.script_versions > 1 ? ` (v${story.production.script_versions})` : ""}
                </Link>
              ) : null}
              {story.status === "archived" || story.status === "rejected" ? (
                <GhostButton className="px-3 py-1.5 text-xs" onClick={() => single(story, "restore")}>Restore</GhostButton>
              ) : (
                <GhostButton className="px-3 py-1.5 text-xs" onClick={() => single(story, "archive")}>Archive</GhostButton>
              )}
            </div>
          </article>
        ))}
      </div>
      {confirmDialog}
    </div>
  );
}
