"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { EpisodeRail } from "@/components/EpisodeRail";
import { NewVideoForm } from "@/components/NewVideoForm";
import { api, NewVideoStatus } from "@/lib/api";

const STEPS: { key: NewVideoStatus["stage"][]; label: string }[] = [
  { key: ["ideas"], label: "Story ideas" },
  { key: ["choose"], label: "Pick one" },
  { key: ["writing"], label: "Script" },
  { key: ["script"], label: "Check script" },
  { key: ["rendering"], label: "Render" },
  { key: ["review"], label: "Review" },
];
const WORKING = new Set(["ideas", "writing", "rendering"]);

function Tracker({ topicId }: { topicId: string }) {
  const [status, setStatus] = useState<NewVideoStatus | null>(null);
  const [error, setError] = useState("");
  const [choosing, setChoosing] = useState("");
  const [wish, setWish] = useState("");
  const [again, setAgain] = useState<"" | "script" | "story">("");

  const load = useCallback(() => api<NewVideoStatus>(`/api/new-video/${topicId}`).then(setStatus).catch((err) => setError(err.message)), [topicId]);
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    if (!status || !WORKING.has(status.stage)) return;
    const timer = setTimeout(load, 3000);
    return () => clearTimeout(timer);
  }, [status, load]);

  async function choose(storyId: string) {
    setChoosing(storyId);
    setError("");
    try {
      setStatus(await api<NewVideoStatus>(`/api/new-video/${topicId}/choose`, { method: "POST", body: JSON.stringify({ story_id: storyId }) }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not use this idea");
    } finally {
      setChoosing("");
    }
  }

  async function regenerate(what: "script" | "story") {
    if (!status) return;
    setAgain(what);
    setError("");
    try {
      const url = what === "script" ? `/api/scripts/${status.script_id}/rewrite` : `/api/new-video/${topicId}/stories`;
      await api(url, { method: "POST", body: JSON.stringify({ guidance: wish }) });
      setWish("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start that");
    } finally {
      setAgain("");
    }
  }

  if (!status) return error ? <Banner tone="bad">{error}</Banner> : <p role="status">Loading…</p>;
  const at = STEPS.findIndex((step) => step.key.includes(status.stage));
  const canChoose = status.stage === "choose" || (status.stage === "failed" && !status.script_id && status.stories.length > 0);
  return (
    <div>
      <EpisodeRail kind="topic" id={topicId} active="idea" />
      <PageHeader kicker="New video" title={status.topic.title}
        action={<Link className="rounded-full border border-line bg-card px-4 py-2 text-sm" href="/new">+ Another</Link>} />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      <ol className="mb-4 flex flex-wrap gap-2 text-xs">
        {STEPS.map((step, i) => (
          <li key={step.label}>
            <StatusBadge tone={status.stage === "failed" && i === Math.max(at, 0) ? "bad" : i < at ? "good" : i === at ? "accent" : "neutral"}>
              {i < at ? "✓ " : ""}{step.label}
            </StatusBadge>
          </li>
        ))}
      </ol>
      <Banner tone={status.stage === "failed" ? "bad" : status.stage === "review" ? "good" : "warn"}>
        <span role="status">{status.message}</span>
      </Banner>

      {status.stage === "script" && status.script_id ? (
        <Link className="inline-block rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white" href={`/scripts/${status.script_id}`}>
          Check the script &amp; storyboard →
        </Link>
      ) : null}
      {(status.stage === "script" && status.script_status === "draft") || canChoose || (status.stage === "failed" && !status.script_id) ? (
        <section className="desk-card mt-4 p-4">
          <h2 className="font-medium">Not happy with it?</h2>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input className="field min-w-[200px] flex-1 !w-auto" aria-label="What should change (optional)" placeholder="What should change? (optional) e.g. funnier ending"
              value={wish} maxLength={300} onChange={(e) => setWish(e.target.value)} />
            {status.stage === "script" ? (
              <GhostButton disabled={Boolean(again)} onClick={() => regenerate("script")}>{again === "script" ? "Starting…" : "↻ Write the script again"}</GhostButton>
            ) : null}
            <GhostButton disabled={Boolean(again)} onClick={() => regenerate("story")}>
              {again === "story" ? "Starting…" : status.stage === "script" ? "↻ New story and script" : "↻ New story"}
            </GhostButton>
          </div>
          {status.stage === "script" ? (
            <p className="mt-2 text-xs text-muted">
              Writing again keeps this script until the new one is ready. A new story puts this script aside straight away; you can still open it in Scripts.
            </p>
          ) : null}
        </section>
      ) : null}
      {(status.stage === "rendering" || status.stage === "review") && status.episode ? (
        <Link className="inline-block rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white" href={`/production/${status.episode.id}`}>
          {status.stage === "rendering" ? "Watch the render →" : "Review the video →"}
        </Link>
      ) : null}

      {status.stories.length ? (
        <section className="mt-6">
          <h2 className="font-display text-2xl">Story ideas</h2>
          <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
            {status.stories.map((story) => {
              const picked = status.draft?.story_id === story.id;
              return (
                <article key={story.id} className={`desk-card p-4 ${picked ? "ring-2 ring-accent/40" : ""}`}>
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="font-medium">{story.title}</h3>
                    <StatusBadge tone={story.score >= 60 ? "good" : "neutral"}>{story.score.toFixed(0)}</StatusBadge>
                  </div>
                  {story.hook ? <p className="mt-1 text-sm italic">“{story.hook}”</p> : null}
                  <p className="mt-1 text-sm text-muted">{story.summary}</p>
                  {story.review_note ? <p className="mt-1 text-xs text-muted">Reviewer: {story.review_note}</p> : null}
                  {story.blocking.length ? <p className="mt-1 text-xs text-bad">Can&apos;t be used: {story.blocking.join(", ")}</p> : null}
                  <div className="mt-3 flex gap-2">
                    {picked ? <StatusBadge tone="accent">Chosen</StatusBadge> : canChoose && !story.blocking.length ? (
                      <PrimaryButton disabled={Boolean(choosing)} onClick={() => choose(story.id)}>
                        {choosing === story.id ? "Starting…" : "Make this one"}
                      </PrimaryButton>
                    ) : null}
                    <Link className="rounded-full border border-line bg-card px-3 py-2 text-xs" href={`/stories/${story.id}`}>Open</Link>
                  </div>
                </article>
              );
            })}
          </div>
        </section>
      ) : null}
      {status.stage === "failed" && !status.stories.length ? (
        <GhostButton className="mt-4" onClick={() => location.assign("/new")}>Start again</GhostButton>
      ) : null}
    </div>
  );
}

function NewVideoPage() {
  const params = useSearchParams();
  const topic = params.get("topic");
  const show = params.get("show") || "";
  const idea = params.get("idea") || "";
  return topic ? <Tracker topicId={topic} /> : <NewVideoForm key={`${show}-${idea}`} show={show} ideaId={idea} />;
}

export default function Page() {
  return (
    <Suspense fallback={<p role="status">Loading…</p>}>
      <NewVideoPage />
    </Suspense>
  );
}
