"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { Crumbs } from "@/components/ChannelTabs";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { EpisodeRail } from "@/components/EpisodeRail";
import { TemplateThumb, engineLabel, isTemplate, renderTimeLabel } from "@/components/templates";
import { api, ContentTemplate, NewVideoStatus } from "@/lib/api";

type SeriesRow = { id: string; name: string; status: string; template_id: string | null };
type TopicRow = { id: string; title: string; status: string };

const STEPS: { key: NewVideoStatus["stage"][]; label: string }[] = [
  { key: ["ideas"], label: "Story ideas" },
  { key: ["choose"], label: "Pick one" },
  { key: ["writing"], label: "Script" },
  { key: ["script"], label: "Check script" },
  { key: ["rendering"], label: "Render" },
  { key: ["review"], label: "Review" },
];
const WORKING = new Set(["ideas", "writing", "rendering"]);

function Choice({ checked, onChange, title, detail, name }: {
  checked: boolean; onChange: () => void; title: string; detail: string; name: string;
}) {
  return (
    <label className={`flex cursor-pointer gap-3 rounded-xl border p-3 text-sm ${checked ? "border-accent bg-accent/5" : "border-line bg-card"}`}>
      <input type="radio" name={name} checked={checked} onChange={onChange} className="mt-1" />
      <span>
        <span className="font-medium">{title}</span>
        <span className="block text-muted">{detail}</span>
      </span>
    </label>
  );
}

function NewVideoForm({ show, ideaId }: { show: string; ideaId: string }) {
  const router = useRouter();
  const [idea, setIdea] = useState("");
  const [topicId, setTopicId] = useState(ideaId);
  const [templateId, setTemplateId] = useState("");
  const [seriesId, setSeriesId] = useState(show);
  const [guidance, setGuidance] = useState("");
  const [ideas, setIdeas] = useState(3);
  const [pick, setPick] = useState<"me" | "best">("me");
  const [then, setThen] = useState<"review" | "render">("review");
  const [templates, setTemplates] = useState<ContentTemplate[]>([]);
  const [series, setSeries] = useState<SeriesRow[]>([]);
  const [topics, setTopics] = useState<TopicRow[]>([]);
  const [error, setError] = useState("");
  const [similar, setSimilar] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<ContentTemplate[]>("/api/templates?kind=template").then((rows) => setTemplates(rows.filter(isTemplate))).catch(() => {});
    api<{ series: SeriesRow[] }>("/api/series").then((data) => setSeries(data.series.filter((s) => s.status === "active" || s.id === show))).catch(() => {});
  }, [show]);
  // Only the ideas of the chosen show are offered.
  useEffect(() => {
    api<TopicRow[]>(`/api/topics?status=accepted&limit=100${seriesId ? `&series_id=${seriesId}` : ""}`).then(setTopics).catch(() => {});
  }, [seriesId]);

  const channelDefault = templates.find((t) => t.is_default);
  const showRow = series.find((s) => s.id === seriesId);
  const seriesTemplate = showRow?.template_id || "";
  const shown = templateId || seriesTemplate || channelDefault?.id || "";

  async function start(allowSimilar = false) {
    setBusy(true);
    setError("");
    try {
      const result = await api<{ topic_id: string }>("/api/new-video", {
        method: "POST",
        body: JSON.stringify({
          idea: topicId ? "" : idea, topic_id: topicId || null, template_id: templateId || null,
          series_id: seriesId || null, guidance, ideas, pick_story: pick, after_script: then, allow_similar: allowSimilar,
        }),
      });
      router.push(`/new?topic=${result.topic_id}`);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not start";
      setError(message);
      setSimilar(message.startsWith("Very similar"));
    } finally {
      setBusy(false);
    }
  }

  const ready = Boolean(topicId) || idea.trim().length >= 3;
  return (
    <div>
      <Crumbs items={[{ label: "Shows", href: "/shows" }, ...(showRow ? [{ label: showRow.name, href: `/shows/${showRow.id}` }] : []), { label: "New video" }]} />
      <PageHeader kicker="Make" title="New video" subtitle="Say what it's about. We'll write story ideas, a script and the video, and stop where you choose." />
      {error ? (
        <Banner tone="bad">
          {error}
          {similar ? <button className="ml-2 underline" type="button" onClick={() => start(true)}>Make it anyway</button> : null}
        </Banner>
      ) : null}
      <div className="space-y-4">
        <section className="desk-card p-5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="font-display text-2xl">1 · Show and idea</h2>
            {series.length ? (
              <label className="text-sm text-muted">Show&nbsp;
                <select className="field" value={seriesId} onChange={(e) => { setSeriesId(e.target.value); setTopicId(""); }}>
                  <option value="">None</option>
                  {series.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </label>
            ) : null}
          </div>
          {seriesId ? <p className="mt-1 text-sm text-muted">The show&apos;s characters play the parts, with their own voices.</p> : null}
          <input className="field mt-2 w-full" placeholder="e.g. Bunty hides the TV remote before exams" value={idea} maxLength={300}
            disabled={Boolean(topicId)} onChange={(e) => setIdea(e.target.value)} />
          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-muted">
            <span>or use an idea you accepted:</span>
            <select className="field" value={topicId} onChange={(e) => setTopicId(e.target.value)}>
              <option value="">—</option>
              {topics.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
            </select>
          </div>
          <textarea className="field mt-3 w-full" rows={2} maxLength={600} placeholder="Anything the story must have (optional)"
            value={guidance} onChange={(e) => setGuidance(e.target.value)} />
        </section>

        <section className="desk-card p-5">
          <h2 className="font-display text-2xl">2 · Look</h2>
          <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
            {templates.map((t) => (
              <button key={t.id} type="button" onClick={() => setTemplateId(t.id === templateId ? "" : t.id)}
                className={`rounded-xl border p-2 text-left text-xs ${shown === t.id ? "border-accent ring-2 ring-accent/30" : "border-line"}`}>
                <TemplateThumb template={t} />
                <span className="mt-1 block font-medium text-sm">{t.name}</span>
                <span className="block text-muted">{engineLabel(t.engine)}</span>
                <span className="block text-muted">
                  {t.id === channelDefault?.id ? "Channel default · " : t.id === seriesTemplate ? "This show's look · " : ""}
                  {renderTimeLabel(t.est_render_s)}
                </span>
              </button>
            ))}
          </div>
        </section>

        <section className="desk-card p-5">
          <h2 className="font-display text-2xl">3 · How far to go</h2>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-2">
              <p className="text-xs uppercase tracking-[0.18em] text-muted">Story ideas</p>
              <Choice name="pick" checked={pick === "me"} onChange={() => setPick("me")} title="Show me the ideas"
                detail="You pick the one to make." />
              <Choice name="pick" checked={pick === "best"} onChange={() => setPick("best")} title="Pick the best for me"
                detail="The highest-scoring idea with no problems is written straight away." />
              <label className="block text-sm text-muted">Ideas to write&nbsp;
                <select className="field" value={ideas} onChange={(e) => setIdeas(Number(e.target.value))}>
                  {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
              </label>
            </div>
            <div className="space-y-2">
              <p className="text-xs uppercase tracking-[0.18em] text-muted">After the script</p>
              <Choice name="then" checked={then === "review"} onChange={() => setThen("review")} title="Stop so I can check it"
                detail="You read the script and its storyboard, then approve the render." />
              <Choice name="then" checked={then === "render"} onChange={() => setThen("render")} title="Render it"
                detail="Rendered straight away if the checks find nothing; otherwise it waits for you. Nothing is published without you." />
            </div>
          </div>
        </section>

        <div className="flex justify-end">
          <PrimaryButton disabled={!ready || busy} onClick={() => start(false)}>
            {busy ? "Starting…" : pick === "best" ? "Make the video" : "Write story ideas"}
          </PrimaryButton>
        </div>
      </div>
    </div>
  );
}

function Tracker({ topicId }: { topicId: string }) {
  const [status, setStatus] = useState<NewVideoStatus | null>(null);
  const [error, setError] = useState("");
  const [choosing, setChoosing] = useState("");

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
