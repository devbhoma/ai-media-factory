"use client";

import Link from "next/link";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Banner, EmptyState, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import {
  ActualBadge,
  CategoryCascade,
  CategoryPicker,
  ConfigSummary,
  StoryRunProgress,
  ContentConfigForm,
  pathLabel,
  useCategories,
  useContentOptions,
} from "@/components/content";
import { defaultLabel, TemplateSelect } from "@/components/templates";
import { api, bulkTopics, ContentConfig, ContentTemplate, restoreTopic, StoryRun, Topic } from "@/lib/api";
import { useResearchUpdates, useStoryUpdates } from "@/lib/realtime";
import { ShowChip, ShowFilter, useShow } from "@/components/ShowFilter";

import { EpisodeTabs } from "@/components/ChannelTabs";
const DECISIONS: Record<string, string> = {
  strong: "Strong candidate",
  review: "Review",
  weak: "Weak signal",
  hard_to_produce: "Hard to produce",
};

type StatusFilter = "active" | "new" | "accepted" | "scripted" | "dismissed" | "all";
type TopicAction = "accept" | "dismiss" | "restore";

function statusTone(status: string): "good" | "accent" | "neutral" | "bad" {
  if (status === "accepted") return "good";
  if (status === "scripted") return "accent";
  if (status === "dismissed") return "bad";
  return "neutral";
}

function runActive(run?: StoryRun) {
  return run && (run.status === "queued" || run.status === "running");
}

export default function TopicsPage() {
  return (
    <Suspense fallback={<p className="text-muted">Loading topics…</p>}>
      <TopicsView />
    </Suspense>
  );
}

function TopicsView() {
  const search = useSearchParams();
  const options = useContentOptions();
  const { categories } = useCategories();
  const [templates, setTemplates] = useState<ContentTemplate[]>([]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>(
    // Default shows new ideas too (series topics arrive as "new"), not only accepted ones.
    (search.get("status") as StatusFilter) || "all",
  );
  const [categoryFilter, setCategoryFilter] = useState<string | null>(search.get("category"));
  const [automatedFilter, setAutomatedFilter] = useState<"" | "true" | "false">(
    (search.get("automated") as "" | "true" | "false") || "",
  );
  const [queryText, setQueryText] = useState("");
  const [view, setView] = useState<"cards" | "table">("cards");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [runs, setRuns] = useState<Record<string, StoryRun>>({});
  const [selected, setSelected] = useState<string[]>([]);
  const [bulkBusy, setBulkBusy] = useState(false);

  const [show] = useShow();
  const load = useCallback(async () => {
    const params = new URLSearchParams({ limit: "300" });
    if (show) params.set("series_id", show);
    if (statusFilter !== "all") params.set("status", statusFilter);
    if (categoryFilter) params.set("category_id", categoryFilter);
    if (automatedFilter) params.set("automated", automatedFilter);
    if (queryText.trim()) params.set("q", queryText.trim());
    const rows = await api<Topic[]>(`/api/topics?${params.toString()}`);
    setTopics(rows);
    setSelected((current) => current.filter((id) => rows.some((row) => row.id === id)));
  }, [statusFilter, categoryFilter, automatedFilter, queryText, show]);

  useEffect(() => {
    const timer = setTimeout(() => load().catch((err) => setError(err.message)), 200);
    return () => clearTimeout(timer);
  }, [load]);

  useEffect(() => {
    api<ContentTemplate[]>("/api/templates").then(setTemplates).catch(() => {});
    api<StoryRun[]>("/api/story-runs")
      .then((rows) => {
        const latest: Record<string, StoryRun> = {};
        rows.forEach((run) => {
          const recent = Date.now() - Date.parse(run.updated_at || run.created_at || "") < 10 * 60 * 1000;
          if (!latest[run.topic_id] && (runActive(run) || recent)) latest[run.topic_id] = run;
        });
        setRuns(latest);
      })
      .catch(() => {});
  }, []);

  useResearchUpdates({
    onSnapshot: (_snapshot, type) => {
      if (type === "research.completed") load().catch(() => {});
    },
    onResync: () => load().catch(() => {}),
  });

  useStoryUpdates({
    onRun: (run) => {
      setRuns((current) => ({ ...current, [run.topic_id]: run }));
      if (run.status !== "queued" && run.status !== "running") load().catch(() => {});
    },
  });

  // Fallback when the live connection is down: poll while any batch is running.
  const anyRunning = Object.values(runs).some((run) => runActive(run));
  useEffect(() => {
    if (!anyRunning) return;
    const timer = setInterval(() => {
      api<StoryRun[]>("/api/story-runs")
        .then((rows) => {
          setRuns((current) => {
            const next = { ...current };
            rows.forEach((run) => {
              const known = next[run.topic_id];
              if (!known || known.id === run.id || Date.parse(run.created_at || "") > Date.parse(known.created_at || "")) next[run.topic_id] = run;
            });
            return next;
          });
        })
        .catch(() => {});
    }, 5000);
    return () => clearInterval(timer);
  }, [anyRunning]);

  async function bulk(action: TopicAction) {
    if (!selected.length) return;
    setBulkBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await bulkTopics(selected, action);
      const failed = result.results.filter((row) => !row.ok);
      const done = result.results.length - failed.length;
      const verb = action === "accept" ? "accepted" : action === "dismiss" ? "dismissed" : "restored";
      setMessage(`${done} topic${done === 1 ? "" : "s"} ${verb}${failed.length ? `, ${failed.length} skipped` : ""}.`);
      if (failed.length) setError(Array.from(new Set(failed.map((row) => row.error))).join(" "));
      setSelected([]);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bulk action failed");
    } finally {
      setBulkBusy(false);
    }
  }

  function toggle(id: string, on: boolean) {
    setSelected((list) => (on ? [...list, id] : list.filter((item) => item !== id)));
  }

  async function act(id: string, action: TopicAction) {
    setError("");
    setMessage("");
    try {
      if (action === "restore") await restoreTopic(id);
      else await api(`/api/topics/${id}/${action}`, { method: "POST" });
      await load();
      if (action === "accept") setMessage("Topic accepted. Generate stories for it, or open it to configure production.");
      if (action === "restore") setMessage("Topic restored.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update the topic");
    }
  }

  async function generate(topic: Topic, count: number) {
    setError("");
    setMessage("");
    try {
      const run = await api<StoryRun>(`/api/topics/${topic.id}/stories/generate`, {
        method: "POST",
        body: JSON.stringify({ count, idempotency_key: `${topic.id}-${Date.now()}` }),
      });
      setRuns((current) => ({ ...current, [topic.id]: run }));
      if (run.status !== "queued" && run.status !== "running") await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate stories");
    }
  }

  return (
    <div>
      <EpisodeTabs />
      <PageHeader
        kicker="Pipeline · Topics"
        title="Topics"
        subtitle="Reusable story themes. Each topic can produce many unique stories, organised under your category tree and production preferences."
        action={
          <>
            <ShowFilter />
            <PrimaryButton onClick={() => setAdding((v) => !v)}>{adding ? "Close form" : "+ New topic"}</PrimaryButton>
            <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm hover:border-ink/40" href="/stories">
              Stories library →
            </Link>
          </>
        }
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}

      {adding ? (
        <NewTopicForm
          categories={categories}
          templates={templates}
          options={options}
          onCancel={() => setAdding(false)}
          onCreated={async (topic) => {
            setAdding(false);
            setMessage(`“${topic.title}” saved${topic.status === "accepted" ? " and accepted" : ""}.`);
            await load();
          }}
        />
      ) : null}

      <div className="desk-card mb-4 grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-[1.2fr_1.4fr_0.8fr_0.8fr_auto]">
        <label className="block text-xs uppercase tracking-wide text-muted">
          Search
          <input className="field mt-1 text-sm normal-case" placeholder="Title or angle…" value={queryText}
            onChange={(e) => setQueryText(e.target.value)} />
        </label>
        <div className="text-xs uppercase tracking-wide text-muted">
          Category (includes subcategories)
          <div className="mt-1 normal-case tracking-normal">
            <CategoryPicker categories={categories} value={categoryFilter} onChange={setCategoryFilter} />
          </div>
        </div>
        <label className="block text-xs uppercase tracking-wide text-muted">
          Status
          <select className="field mt-1 text-sm normal-case" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}>
            <option value="all">All but dismissed</option>
            <option value="new">New (not accepted yet)</option>
            <option value="active">Active (accepted + scripted)</option>
            <option value="accepted">Accepted</option>
            <option value="scripted">Scripted</option>
            <option value="dismissed">Dismissed</option>
          </select>
        </label>
        <label className="block text-xs uppercase tracking-wide text-muted">
          Automation
          <select className="field mt-1 text-sm normal-case" value={automatedFilter} onChange={(e) => setAutomatedFilter(e.target.value as typeof automatedFilter)}>
            <option value="">Any</option>
            <option value="true">Automated</option>
            <option value="false">Manual</option>
          </select>
        </label>
        <div className="flex items-end gap-1">
          {(["cards", "table"] as const).map((mode) => (
            <button key={mode} type="button" onClick={() => setView(mode)}
              className={`rounded-full border px-3 py-2 text-xs ${view === mode ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted"}`}>
              {mode === "cards" ? "Cards" : "Table"}
            </button>
          ))}
        </div>
      </div>

      {topics.length > 0 ? (
        <div className="sticky top-14 z-10 mb-3 flex flex-wrap items-center gap-2 rounded-2xl border border-line bg-paper/95 px-3 py-2 text-sm backdrop-blur lg:top-2">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={selected.length > 0 && selected.length === topics.length}
              onChange={(e) => setSelected(e.target.checked ? topics.map((row) => row.id) : [])}
            />
            {selected.length ? `${selected.length} selected` : `${topics.length} topics`}
          </label>
          <div className="ml-auto flex flex-wrap gap-1.5">
            <PrimaryButton className="px-3 py-1.5 text-xs" disabled={!selected.length || bulkBusy} onClick={() => bulk("accept")}>Accept</PrimaryButton>
            <GhostButton className="px-3 py-1.5 text-xs" disabled={!selected.length || bulkBusy} onClick={() => bulk("dismiss")}>Dismiss</GhostButton>
            <GhostButton className="px-3 py-1.5 text-xs" disabled={!selected.length || bulkBusy} onClick={() => bulk("restore")}>Restore</GhostButton>
          </div>
        </div>
      ) : null}

      {topics.length === 0 ? (
        <EmptyState title="No matching topics" description="Adjust the filters, run research from the Overview, or add your own topic." />
      ) : view === "table" ? (
        <div className="desk-card overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase tracking-wide text-muted">
              <tr className="border-b border-line">
                <th className="w-8 pl-4 py-3"><span className="sr-only">Select</span></th>
                <th className="px-4 py-3">Topic</th>
                <th className="px-3 py-3">Category</th>
                <th className="px-3 py-3">Status</th>
                <th className="px-3 py-3 text-right">Stories</th>
                <th className="px-3 py-3 text-right">Published</th>
                <th className="px-3 py-3">Actual results</th>
                <th className="px-3 py-3">Auto</th>
                <th className="px-3 py-3" />
              </tr>
            </thead>
            <tbody>
              {topics.map((topic) => (
                <tr key={topic.id} className="border-b border-line/60 last:border-0">
                  <td className="pl-4 py-2.5">
                    <input type="checkbox" aria-label={`Select ${topic.title}`} checked={selected.includes(topic.id)} onChange={(e) => toggle(topic.id, e.target.checked)} />
                  </td>
                  <td className="px-4 py-2.5">
                    <Link className="font-medium hover:underline" href={`/topics/${topic.id}`}>{topic.title}</Link> <ShowChip show={topic.show} />
                  </td>
                  <td className="px-3 py-2.5 text-xs text-muted">{pathLabel(topic.category_path)}</td>
                  <td className="px-3 py-2.5"><StatusBadge tone={statusTone(topic.status)}>{topic.status}</StatusBadge></td>
                  <td className="px-3 py-2.5 text-right">{topic.stats?.stories_total ?? 0}</td>
                  <td className="px-3 py-2.5 text-right">{topic.stats?.published ?? 0}</td>
                  <td className="px-3 py-2.5 text-xs">
                    {topic.performance ? `${Math.round(topic.performance.avg_views || 0).toLocaleString()} avg views` : <span className="text-muted">No data yet</span>}
                  </td>
                  <td className="px-3 py-2.5 text-xs">{topic.automation?.enabled ? "On" : "–"}</td>
                  <td className="px-3 py-2.5">
                    <TopicActions topic={topic} run={runs[topic.id]} onAct={act} onGenerate={generate} compact />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="grid gap-3 lg:grid-cols-2">
          {topics.map((topic) => (
            <article key={topic.id} className={`desk-card flex flex-col p-4 ${selected.includes(topic.id) ? "border-accent" : ""}`}>
              <div className="flex items-start justify-between gap-3">
                <input
                  type="checkbox"
                  className="mt-1.5 shrink-0"
                  aria-label={`Select ${topic.title}`}
                  checked={selected.includes(topic.id)}
                  onChange={(e) => toggle(topic.id, e.target.checked)}
                />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[11px] uppercase tracking-wide text-muted" title={pathLabel(topic.category_path)}>
                    {pathLabel(topic.category_path)}
                  </p>
                  <Link href={`/topics/${topic.id}`} className="text-lg font-semibold leading-snug hover:underline">
                    {topic.title}
                  </Link>
                  {topic.show ? <div className="mt-1"><ShowChip show={topic.show} /></div> : null}
                </div>
                <div className="shrink-0 text-right">
                  <p className="font-display text-3xl leading-none">{Math.round(topic.latest_score || 0)}</p>
                  <p className="text-[10px] uppercase tracking-wide text-muted" title="Trend research score">
                    {DECISIONS[topic.decision || ""] || "trend score"}
                  </p>
                </div>
              </div>
              {topic.description || topic.angle ? (
                <p className="mt-1 line-clamp-2 text-sm text-ink/80">{topic.description || topic.angle}</p>
              ) : null}
              <div className="mt-2 flex flex-wrap gap-1.5">
                <StatusBadge tone={statusTone(topic.status)}>{topic.status}</StatusBadge>
                {topic.template_name ? <StatusBadge>Profile: {topic.template_name}</StatusBadge> : null}
                {topic.automation?.enabled ? <StatusBadge tone="accent">Automated</StatusBadge> : null}
                {topic.performance ? <ActualBadge views={topic.performance.avg_views} videos={topic.performance.videos} /> : null}
              </div>
              <p className="mt-2 text-xs text-muted">
                <ConfigSummary config={topic.config || {}} options={options} />
              </p>
              <div className="mt-3 grid grid-cols-4 gap-2 rounded-2xl bg-black/[0.03] p-2 text-center text-xs">
                <Stat label="Stories" value={topic.stats?.stories_total ?? 0} />
                <Stat label="To review" value={topic.stats?.stories_draft ?? 0} />
                <Stat label="Approved" value={topic.stats?.stories_approved ?? 0} />
                <Stat label="Published" value={topic.stats?.published ?? 0} />
              </div>
              {runs[topic.id] ? (
                <div className="mt-3">
                  <StoryRunProgress run={runs[topic.id]}
                    storiesHref={`/topics/${topic.id}?tab=stories`}
                    onDismiss={runActive(runs[topic.id]) ? undefined : () => setRuns((current) => {
                      const next = { ...current };
                      delete next[topic.id];
                      return next;
                    })} />
                </div>
              ) : null}
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                <button className="text-xs text-muted underline" type="button" onClick={() => setOpen(open === topic.id ? null : topic.id)}>
                  {open === topic.id ? "Hide research" : "Research & sources"}
                </button>
                <TopicActions topic={topic} run={runs[topic.id]} onAct={act} onGenerate={generate} />
              </div>
              {open === topic.id ? (
                <div className="mt-2 text-xs text-muted">
                  <p>
                    Momentum {topic.breakdown.momentum ?? "–"} · Interest {topic.breakdown.audience_interest ?? "–"} · Competition{" "}
                    {topic.breakdown.competition ?? "–"} · Originality {topic.breakdown.originality ?? "–"} · Feasibility{" "}
                    {topic.breakdown.feasibility ?? "–"}
                  </p>
                  {topic.keywords?.length ? <p className="mt-1">Keywords: {topic.keywords.join(", ")}</p> : null}
                  {topic.source_urls.length ? (
                    <ul className="mt-2 space-y-1">
                      {topic.source_urls.map((source) => (
                        <li key={source.url}>
                          <a className="underline" href={source.url} target="_blank" rel="noreferrer">{source.title}</a> · {source.source_kind}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              ) : null}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div>
      <p className="font-display text-xl leading-none">{value}</p>
      <p className="mt-0.5 text-[10px] uppercase tracking-wide text-muted">{label}</p>
    </div>
  );
}

function TopicActions({
  topic,
  run,
  onAct,
  onGenerate,
  compact = false,
}: {
  topic: Topic;
  run?: StoryRun;
  onAct: (id: string, action: TopicAction) => void;
  onGenerate: (topic: Topic, count: number) => void;
  compact?: boolean;
}) {
  const small = "rounded-full px-3 py-1.5 text-xs";
  if (topic.status === "new") {
    return (
      <div className="flex flex-wrap gap-1.5">
        <GhostButton className={small} onClick={() => onAct(topic.id, "dismiss")}>Dismiss</GhostButton>
        <PrimaryButton className={small} onClick={() => onAct(topic.id, "accept")}>Accept</PrimaryButton>
      </div>
    );
  }
  if (topic.status === "dismissed") {
    return (
      <div className="flex flex-wrap items-center gap-1.5">
        <GhostButton className={small} onClick={() => onAct(topic.id, "restore")}>Restore</GhostButton>
        <Link className="text-xs underline" href={`/topics/${topic.id}`}>View</Link>
      </div>
    );
  }
  const busy = runActive(run);
  return (
    <div className="flex flex-wrap gap-1.5">
      <PrimaryButton className={small} disabled={busy} onClick={() => onGenerate(topic, 1)}>
        {busy ? "Generating…" : "Generate story"}
      </PrimaryButton>
      {!compact ? (
        <GhostButton className={small} disabled={busy} onClick={() => onGenerate(topic, 5)}>Generate 5</GhostButton>
      ) : null}
      <Link className={`${small} border border-line bg-card hover:border-ink/40`} href={`/topics/${topic.id}`}>View</Link>
      {!compact ? (
        <Link className={`${small} border border-line bg-card hover:border-ink/40`} href={`/topics/${topic.id}?tab=configuration`}>Edit</Link>
      ) : null}
    </div>
  );
}

type TopicDraft = { title: string; description: string; keywords: string[] };
type SuggestResponse = { category_path: string[]; source: "ai" | "template"; suggestions: TopicDraft[] };

/**
 * Two steps: pick categories, then review a generated title and description.
 * Nothing has to be typed; every generated field stays editable.
 */
function NewTopicForm({
  categories,
  templates,
  options,
  onCancel,
  onCreated,
}: {
  categories: ReturnType<typeof useCategories>["categories"];
  templates: ContentTemplate[];
  options: ReturnType<typeof useContentOptions>;
  onCancel: () => void;
  onCreated: (topic: Topic) => void;
}) {
  const [step, setStep] = useState<1 | 2>(1);
  const [categoryId, setCategoryId] = useState<string | null>(null);
  const [related, setRelated] = useState<string[]>([]);

  const [ideas, setIdeas] = useState<TopicDraft[]>([]);
  const [seen, setSeen] = useState<string[]>([]);
  const [variant, setVariant] = useState(0);
  const [source, setSource] = useState<"ai" | "template" | null>(null);
  const [generating, setGenerating] = useState(false);
  const [generatedFor, setGeneratedFor] = useState("");

  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [keywords, setKeywords] = useState("");
  const [edited, setEdited] = useState(false);

  const [more, setMore] = useState(false);
  const [templateId, setTemplateId] = useState("");
  const [config, setConfig] = useState<ContentConfig>({});
  const [automate, setAutomate] = useState(false);
  const [storiesPerRun, setStoriesPerRun] = useState(2);
  const [requireApproval, setRequireApproval] = useState(true);
  const [accept, setAccept] = useState(true);
  const [similar, setSimilar] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const category = categories.find((row) => row.id === categoryId);
  const template = templates.find((row) => row.id === templateId);
  const selectionKey = `${categoryId}|${related.join(",")}`;

  function apply(idea: TopicDraft) {
    setTitle(idea.title);
    setDescription(idea.description);
    setKeywords(idea.keywords.join(", "));
    setEdited(false);
    setSimilar(null);
  }

  async function generate(next = false) {
    if (!categoryId) return;
    setGenerating(true);
    setError("");
    const fresh = selectionKey !== generatedFor;
    const avoid = fresh ? [] : Array.from(new Set([...seen, ...ideas.map((idea) => idea.title)]));
    const nextVariant = fresh ? 0 : variant + (next ? 3 : 0);
    try {
      const result = await api<SuggestResponse>("/api/topics/suggest", {
        method: "POST",
        body: JSON.stringify({ category_id: categoryId, related_category_ids: related, variant: nextVariant, avoid: avoid.slice(-30) }),
      });
      setIdeas(result.suggestions);
      setSeen(avoid);
      setVariant(nextVariant);
      setSource(result.source);
      setGeneratedFor(selectionKey);
      if (result.suggestions[0]) apply(result.suggestions[0]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate a topic");
    } finally {
      setGenerating(false);
    }
  }

  function goToReview() {
    setStep(2);
    if (selectionKey !== generatedFor || !title) generate();
  }

  async function save(allowSimilar: boolean) {
    if (title.trim().length < 3 || !categoryId) return;
    setSaving(true);
    setError("");
    try {
      const topic = await api<Topic>("/api/topics", {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          angle: description.trim().slice(0, 1000),
          description: description.trim() || null,
          category_id: categoryId,
          related_category_ids: related,
          keywords: keywords.split(",").map((item) => item.trim()).filter(Boolean),
          template_id: templateId || null,
          config,
          automation: automate ? { enabled: true, stories_per_run: storiesPerRun, require_approval: requireApproval } : undefined,
          accept,
          allow_similar: allowSimilar,
        }),
      });
      onCreated(topic);
    } catch (err) {
      const text = err instanceof Error ? err.message : "Could not create topic";
      if (text.startsWith("Very similar")) setSimilar(text);
      else setError(text);
    } finally {
      setSaving(false);
    }
  }

  const stepBadge = (n: 1 | 2, label: string) => (
    <span className={`inline-flex items-center gap-2 text-sm ${step === n ? "font-semibold text-ink" : "text-muted"}`}>
      <span className={`grid h-6 w-6 place-items-center rounded-full text-xs ${step === n ? "bg-accent text-white" : step > n ? "bg-good/20 text-good" : "bg-black/10"}`}>
        {step > n ? "✓" : n}
      </span>
      {label}
    </span>
  );

  return (
    <div className="desk-card mb-5 space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-display text-2xl">New topic</h2>
        <div className="flex items-center gap-3">
          {stepBadge(1, "Choose categories")}
          <span className="text-muted">→</span>
          {stepBadge(2, "Review title & description")}
        </div>
      </div>
      {error ? <Banner tone="bad">{error}</Banner> : null}

      {step === 1 ? (
        <div className="space-y-4">
          <div>
            <p className="mb-1.5 text-sm">What is this topic about? Go as deep into the subcategories as you like.</p>
            <CategoryCascade categories={categories} value={categoryId} onChange={setCategoryId} />
            {category ? (
              <p className="mt-2 text-sm">
                Selected: <span className="font-medium">{pathLabel(category.path)}</span>
                {category.depth === 0 ? <span className="text-muted"> · a subcategory gives more specific topics</span> : null}
              </p>
            ) : null}
          </div>

          <div className="text-sm">
            <p>
              Also related to <span className="text-muted">(optional, up to 4, blended into the generated idea)</span>
            </p>
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
              {related.map((id) => (
                <span key={id} className="inline-flex items-center gap-1 rounded-full border border-line bg-card px-2 py-0.5 text-xs">
                  {pathLabel(categories.find((row) => row.id === id)?.path)}
                  <button type="button" aria-label="Remove" onClick={() => setRelated((list) => list.filter((item) => item !== id))}>×</button>
                </span>
              ))}
              {related.length < 4 ? (
                <div className="w-72">
                  <CategoryPicker categories={categories} value={null} allowEmpty={false} emptyLabel="+ Add a related category"
                    onChange={(id) => id && id !== categoryId && setRelated((list) => (list.includes(id) ? list : [...list, id]))} />
                </div>
              ) : null}
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <PrimaryButton type="button" disabled={!categoryId} onClick={goToReview}>Generate topic →</PrimaryButton>
            <GhostButton type="button" onClick={onCancel}>Cancel</GhostButton>
          </div>
        </div>
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); save(false); }} className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-black/[0.03] px-3 py-2 text-sm">
            <span>
              <span className="text-muted">Category:</span> <span className="font-medium">{pathLabel(category?.path)}</span>
              {related.length ? <span className="text-muted"> + {related.length} related</span> : null}
            </span>
            <button type="button" className="text-xs underline" onClick={() => setStep(1)}>Change categories</button>
          </div>

          {similar ? (
            <Banner>
              {similar}{" "}
              <button type="button" className="underline" onClick={() => generate(true)}>Generate a different idea</button>
              {" · "}
              <button type="button" className="underline" onClick={() => save(true)}>Create it anyway</button>
            </Banner>
          ) : null}

          {generating && !title ? (
            <p className="py-6 text-center text-sm text-muted">Writing a topic for {category?.name}…</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs text-muted">
                  {source === "ai" ? "Written by AI from your categories." : "Drafted from your categories."}{" "}
                  {edited ? "You've edited it." : "Use it as is, or change anything."}
                </p>
                <GhostButton type="button" className="px-3 py-1.5 text-xs" disabled={generating} onClick={() => generate(true)}>
                  {generating ? "Generating…" : "↻ Another idea"}
                </GhostButton>
              </div>

              {ideas.length > 1 ? (
                <div className="flex flex-wrap gap-1.5">
                  {ideas.map((idea) => (
                    <button key={idea.title} type="button" onClick={() => apply(idea)}
                      className={`rounded-full border px-3 py-1 text-xs transition ${
                        idea.title === title ? "border-accent bg-accent/10 text-ink" : "border-line bg-card text-muted hover:border-ink/40"
                      }`}>
                      {idea.title}
                    </button>
                  ))}
                </div>
              ) : null}

              <label className="block text-sm">
                Topic title
                <input className="field mt-1 text-base font-medium" required minLength={3} maxLength={300} value={title}
                  onChange={(e) => { setTitle(e.target.value); setEdited(true); setSimilar(null); }} />
              </label>
              <label className="block text-sm">
                Description
                <textarea className="field mt-1 min-h-[90px]" value={description}
                  onChange={(e) => { setDescription(e.target.value); setEdited(true); }} />
              </label>
              <label className="block text-sm">
                Keywords <span className="text-muted">(comma separated)</span>
                <input className="field mt-1" value={keywords} onChange={(e) => { setKeywords(e.target.value); setEdited(true); }} />
              </label>
            </>
          )}

          <button type="button" className="text-sm text-muted underline" onClick={() => setMore((v) => !v)}>
            {more ? "Hide production options" : "Production options & automation (optional)…"}
          </button>

          {more ? (
            <div className="space-y-4 rounded-2xl border border-line p-4">
              <label className="block max-w-sm text-xs uppercase tracking-wide text-muted">
                Video template
                <TemplateSelect className="field mt-1 text-sm normal-case" value={templateId} onChange={setTemplateId}
                  templates={templates.filter((row) => row.status === "active")} noneLabel={defaultLabel(templates)} />
              </label>
              <div>
                <p className="mb-2 text-xs uppercase tracking-wide text-muted">
                  Topic preferences {template ? <span className="normal-case">(on top of “{template.name}”)</span> : null}
                </p>
                <ContentConfigForm value={config} onChange={setConfig} options={options}
                  inherited={{ ...(category?.preferences || {}), ...(template?.config || {}) }} compact />
              </div>
              <div className="rounded-2xl bg-black/[0.03] p-3">
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={automate} onChange={(e) => setAutomate(e.target.checked)} />
                  Include this topic in daily automation
                </label>
                {automate ? (
                  <div className="mt-2 flex flex-wrap gap-4 text-sm">
                    <label className="flex items-center gap-2">
                      Stories per run
                      <input type="number" min={1} max={10} className="field w-20 py-1.5" value={storiesPerRun}
                        onChange={(e) => setStoriesPerRun(Number(e.target.value) || 1)} />
                    </label>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={requireApproval} onChange={(e) => setRequireApproval(e.target.checked)} />
                      Stories need my approval
                    </label>
                  </div>
                ) : null}
              </div>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-3">
            <PrimaryButton type="submit" disabled={saving || generating || title.trim().length < 3}>
              {saving ? "Saving…" : accept ? "Save & accept" : "Save topic"}
            </PrimaryButton>
            <GhostButton type="button" onClick={() => setStep(1)}>← Back</GhostButton>
            <GhostButton type="button" onClick={onCancel}>Cancel</GhostButton>
            <label className="flex items-center gap-2 text-sm text-muted">
              <input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} />
              Accept now (ready for stories)
            </label>
          </div>
        </form>
      )}
    </div>
  );
}
