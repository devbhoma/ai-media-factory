"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { defaultLabel, TemplateSelect } from "@/components/templates";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { EpisodeRail } from "@/components/EpisodeRail";
import {
  ActualBadge,
  CategoryPicker,
  ConfigSummary,
  ContentConfigForm,
  optionLabel,
  pathLabel,
  PredictionBadge,
  StoryRunProgress,
  Tabs,
  useCategories,
  useContentOptions,
} from "@/components/content";
import { StoryList } from "@/components/stories";
import {
  api,
  ConfigSource,
  ContentConfig,
  ContentTemplate,
  ResolvedConfig,
  Rollup,
  StoryRun,
  Topic,
  TopicAutomation,
  TopicHistoryRow,
} from "@/lib/api";
import { episodeStateLabel, scriptStatusLabel } from "@/lib/labels";
import { useStoryUpdates } from "@/lib/realtime";

type Tab = "overview" | "stories" | "configuration" | "history" | "analytics" | "automation";

const TABS: Array<[Tab, string]> = [
  ["overview", "Overview"],
  ["stories", "Stories"],
  ["configuration", "Configuration"],
  ["history", "Production history"],
  ["analytics", "Analytics"],
  ["automation", "Automation"],
];

const AUTOMATION_DEFAULTS: TopicAutomation = {
  enabled: false,
  stories_per_run: 2,
  max_stories_per_day: 3,
  frequency_days: 1,
  require_approval: true,
  auto_script: false,
};

type TopicAnalytics = {
  topic: Rollup | null;
  channel_baseline: Rollup | null;
  stories: Array<{ story_id: string; title: string; predicted_engagement: number; actual: Rollup | null }>;
};

export default function TopicDetailPage() {
  return (
    <Suspense fallback={<p className="text-muted">Loading topic…</p>}>
      <TopicDetail />
    </Suspense>
  );
}

function TopicDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const search = useSearchParams();
  const [tab, setTab] = useState<Tab>((search.get("tab") as Tab) || "overview");
  const [topic, setTopic] = useState<Topic | null>(null);
  const [run, setRun] = useState<StoryRun | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [count, setCount] = useState(3);
  const [guidance, setGuidance] = useState("");
  const [storiesVersion, setStoriesVersion] = useState(0);

  const load = useCallback(async () => {
    setTopic(await api<Topic>(`/api/topics/${id}`));
  }, [id]);

  useEffect(() => {
    load().catch((err) => setError(err.message));
    api<StoryRun[]>(`/api/story-runs?topic_id=${id}`)
      .then((rows) => {
        // Show the latest batch only if it is still running or finished in the last 10 minutes.
        const latest = rows[0];
        const recent = latest && Date.now() - Date.parse(latest.updated_at || latest.created_at || "") < 10 * 60 * 1000;
        setRun(latest && (latest.status === "queued" || latest.status === "running" || recent) ? latest : null);
      })
      .catch(() => {});
  }, [id, load]);

  useStoryUpdates({
    topicId: id,
    onRun: (next) => {
      setRun(next);
      if (next.status === "completed" || next.status === "partial") {
        load().catch(() => {});
        setStoriesVersion((v) => v + 1);
      }
    },
    onResync: () => load().catch(() => {}),
  });

  // Fallback when the live connection is down: poll the batch until it finishes.
  const runActive = run?.status === "queued" || run?.status === "running";
  useEffect(() => {
    if (!runActive) return;
    const timer = setInterval(() => {
      api<StoryRun[]>(`/api/story-runs?topic_id=${id}`)
        .then((rows) => {
          const latest = rows[0];
          if (!latest) return;
          setRun(latest);
          if (latest.status !== "queued" && latest.status !== "running") {
            setStoriesVersion((v) => v + 1);
            load().catch(() => {});
          }
        })
        .catch(() => {});
    }, 5000);
    return () => clearInterval(timer);
  }, [runActive, id, load]);

  function switchTab(next: Tab) {
    setTab(next);
    router.replace(`/topics/${id}?tab=${next}`, { scroll: false });
  }

  async function generate() {
    setError("");
    setMessage("");
    try {
      const next = await api<StoryRun>(`/api/topics/${id}/stories/generate`, {
        method: "POST",
        body: JSON.stringify({ count, guidance, idempotency_key: `${id}-${Date.now()}` }),
      });
      setRun(next);
      if (next.status === "completed" || next.status === "partial") {
        setStoriesVersion((v) => v + 1);
        await load();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate stories");
    }
  }

  async function setStatus(action: "accept" | "dismiss") {
    setError("");
    try {
      await api(`/api/topics/${id}/${action}`, { method: "POST" });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update the topic");
    }
  }

  if (!topic) {
    return error ? <Banner tone="bad">{error}</Banner> : <p className="text-muted">Loading topic…</p>;
  }

  const running = run && (run.status === "queued" || run.status === "running");
  const usable = topic.status === "accepted" || topic.status === "scripted";

  return (
    <div>
      <p className="mb-2 text-sm">
        <Link className="text-muted underline" href="/topics">← Topics</Link>
      </p>
      <EpisodeRail kind="topic" id={id} active="idea" />
      <PageHeader
        kicker={pathLabel(topic.category_path)}
        title={topic.title}
        subtitle={topic.description || topic.angle}
        action={
          topic.status === "new" ? (
            <>
              <GhostButton onClick={() => setStatus("dismiss")}>Dismiss</GhostButton>
              <PrimaryButton onClick={() => setStatus("accept")}>Accept topic</PrimaryButton>
            </>
          ) : topic.status === "dismissed" ? (
            <PrimaryButton onClick={() => setStatus("accept")}>Accept topic</PrimaryButton>
          ) : null
        }
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}

      {usable ? (
        <section className="desk-card mb-4 flex flex-wrap items-end gap-3 p-4">
          <label className="block text-xs uppercase tracking-wide text-muted">
            Stories
            <select className="field mt-1 w-24 text-sm" value={count} onChange={(e) => setCount(Number(e.target.value))}>
              {[1, 2, 3, 5, 8, 10].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <label className="block min-w-[240px] flex-1 text-xs uppercase tracking-wide text-muted">
            Guidance for this batch (optional)
            <input className="field mt-1 text-sm normal-case" placeholder="e.g. focus on night races, add a comic sidekick"
              value={guidance} onChange={(e) => setGuidance(e.target.value)} />
          </label>
          <PrimaryButton onClick={generate} disabled={Boolean(running)}>
            {running ? `Generating ${run?.requested ?? ""}…` : `Generate ${count} unique stor${count === 1 ? "y" : "ies"}`}
          </PrimaryButton>
          {run ? (
            <div className="w-full">
              <StoryRunProgress run={run} onDismiss={running ? undefined : () => setRun(null)}
                storiesHref={tab === "stories" ? undefined : `/topics/${id}?tab=stories`} />
            </div>
          ) : (
            <p className="w-full text-xs text-muted">
              Each new story is checked against every story under this topic and similar titles across the channel; near-duplicates are skipped automatically.
            </p>
          )}
        </section>
      ) : (
        <Banner>Accept this topic to generate stories from it.</Banner>
      )}

      <Tabs tabs={TABS} value={tab} onChange={switchTab} />

      {tab === "overview" ? <OverviewTab topic={topic} onOpenStories={() => switchTab("stories")} /> : null}
      {tab === "stories" ? (
        <div>
          <ManualStoryForm topicId={topic.id} onCreated={() => { setStoriesVersion((v) => v + 1); load().catch(() => {}); }} />
          <StoryList key={storiesVersion} topicId={topic.id} onChanged={() => load().catch(() => {})} />
        </div>
      ) : null}
      {tab === "configuration" ? <ConfigurationTab topic={topic} onSaved={(next) => { setTopic(next); setMessage("Topic saved."); }} /> : null}
      {tab === "history" ? <HistoryTab topicId={topic.id} /> : null}
      {tab === "analytics" ? <AnalyticsTab topicId={topic.id} /> : null}
      {tab === "automation" ? <AutomationTab topic={topic} onSaved={(next) => { setTopic(next); setMessage("Automation saved."); }} /> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ overview */

function OverviewTab({ topic, onOpenStories }: { topic: Topic; onOpenStories: () => void }) {
  const options = useContentOptions();
  const stats = topic.stats || {};
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <section className="desk-card p-5 lg:col-span-2">
        <h2 className="font-display text-2xl">Pipeline</h2>
        <div className="mt-3 grid grid-cols-3 gap-3 sm:grid-cols-6">
          {[
            ["Stories", stats.stories_total],
            ["To review", stats.stories_draft],
            ["Approved", stats.stories_approved],
            ["Rejected", stats.stories_rejected],
            ["Scripts", stats.scripts],
            ["Published", stats.published],
          ].map(([label, value]) => (
            <button key={String(label)} type="button" onClick={onOpenStories} className="rounded-2xl bg-black/[0.03] p-3 text-left hover:bg-black/[0.06]">
              <p className="font-display text-3xl leading-none">{(value as number) ?? 0}</p>
              <p className="mt-1 text-[11px] uppercase tracking-wide text-muted">{label}</p>
            </button>
          ))}
        </div>
        <dl className="mt-5 grid gap-3 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-xs uppercase tracking-wide text-muted">Category</dt>
            <dd>{pathLabel(topic.category_path)}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-muted">Related categories</dt>
            <dd>{topic.related_categories?.length ? topic.related_categories.map((row) => pathLabel(row.path)).join("; ") : "–"}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-muted">Content profile</dt>
            <dd>{topic.template_name || "–"}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-muted">Topic preferences</dt>
            <dd><ConfigSummary config={topic.config || {}} options={options} /></dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-muted">Keywords</dt>
            <dd>{topic.keywords?.length ? topic.keywords.join(", ") : "–"}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-muted">Last story generated</dt>
            <dd>{topic.last_story_at ? new Date(topic.last_story_at).toLocaleString() : "Never"}</dd>
          </div>
        </dl>
      </section>
      <div className="space-y-4">
        <section className="desk-card p-5">
          <h2 className="font-display text-2xl">Results</h2>
          <p className="mt-1 text-xs text-muted">Measured from YouTube analytics only.</p>
          <div className="mt-3">
            {topic.performance ? (
              <ActualBadge views={topic.performance.avg_views} videos={topic.performance.videos} />
            ) : (
              <p className="text-sm text-muted">No published results yet.</p>
            )}
          </div>
        </section>
        <section className="desk-card p-5">
          <h2 className="font-display text-2xl">Research signal</h2>
          <p className="mt-2 text-sm">
            Trend score <span className="font-semibold">{Math.round(topic.latest_score || 0)}</span>
            {topic.decision ? ` · ${topic.decision.replace(/_/g, " ")}` : ""}
          </p>
          <p className="mt-1 text-xs text-muted">{topic.is_manual ? "Added manually." : `${topic.source_urls.length} research sources.`}</p>
          <p className="mt-3 text-sm">
            Automation:{" "}
            <StatusBadge tone={topic.automation?.enabled ? "accent" : "neutral"}>{topic.automation?.enabled ? "On" : "Off"}</StatusBadge>
          </p>
        </section>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ manual story */

function ManualStoryForm({ topicId, onCreated }: { topicId: string; onCreated: () => void }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ title: "", hook: "", summary: "", conflict: "", ending: "" });
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      await api(`/api/topics/${topicId}/stories`, { method: "POST", body: JSON.stringify(form) });
      setForm({ title: "", hook: "", summary: "", conflict: "", ending: "" });
      setOpen(false);
      onCreated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the story");
    } finally {
      setSaving(false);
    }
  }

  if (!open) {
    return (
      <div className="mb-3 flex justify-end">
        <GhostButton onClick={() => setOpen(true)}>+ Write a story myself</GhostButton>
      </div>
    );
  }
  return (
    <form onSubmit={save} className="desk-card mb-4 space-y-3 p-4">
      <h3 className="font-display text-xl">New story</h3>
      {error ? <Banner tone="bad">{error}</Banner> : null}
      <input className="field" required minLength={3} maxLength={100} placeholder="Title" value={form.title}
        onChange={(e) => setForm({ ...form, title: e.target.value })} />
      <input className="field" placeholder="Hook: the first line viewers hear" value={form.hook}
        onChange={(e) => setForm({ ...form, hook: e.target.value })} />
      <textarea className="field min-h-[70px]" placeholder="Summary" value={form.summary}
        onChange={(e) => setForm({ ...form, summary: e.target.value })} />
      <div className="grid gap-3 sm:grid-cols-2">
        <input className="field" placeholder="Conflict" value={form.conflict} onChange={(e) => setForm({ ...form, conflict: e.target.value })} />
        <input className="field" placeholder="Ending / twist" value={form.ending} onChange={(e) => setForm({ ...form, ending: e.target.value })} />
      </div>
      <div className="flex gap-2">
        <PrimaryButton type="submit" disabled={saving}>{saving ? "Saving…" : "Save story"}</PrimaryButton>
        <GhostButton type="button" onClick={() => setOpen(false)}>Cancel</GhostButton>
      </div>
    </form>
  );
}

/* ------------------------------------------------------------------ configuration */

/** Values and sources from every layer except the topic itself, so empty topic fields show what they inherit. */
function inheritedFrom(resolved: ResolvedConfig | null) {
  const values: ContentConfig = {};
  const sources: Record<string, ConfigSource> = {};
  (resolved?.layers || []).forEach((layer) => {
    if (layer.kind === "topic" || layer.kind === "story" || layer.kind === "request") return;
    Object.entries(layer.values || {}).forEach(([key, value]) => {
      if (value === null || value === undefined || (Array.isArray(value) && !value.length)) return;
      (values as Record<string, unknown>)[key] = value;
      sources[key] = { kind: layer.kind as ConfigSource["kind"], name: layer.name };
    });
  });
  return { values, sources };
}

function ConfigurationTab({ topic, onSaved }: { topic: Topic; onSaved: (topic: Topic) => void }) {
  const options = useContentOptions();
  const { categories } = useCategories();
  const [templates, setTemplates] = useState<ContentTemplate[]>([]);
  const [resolved, setResolved] = useState<ResolvedConfig | null>(null);
  const [title, setTitle] = useState(topic.title);
  const [description, setDescription] = useState(topic.description || topic.angle || "");
  const [keywords, setKeywords] = useState((topic.keywords || []).join(", "));
  const [categoryId, setCategoryId] = useState<string | null>(topic.category_id || null);
  const [related, setRelated] = useState<string[]>((topic.related_categories || []).map((row) => row.id));
  const [templateId, setTemplateId] = useState(topic.template_id || "");
  const [config, setConfig] = useState<ContentConfig>(topic.config || {});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const loadResolved = useCallback(() => {
    api<ResolvedConfig>(`/api/topics/${topic.id}/config`).then(setResolved).catch(() => {});
  }, [topic.id]);

  useEffect(() => {
    api<ContentTemplate[]>("/api/templates").then(setTemplates).catch(() => {});
    loadResolved();
  }, [loadResolved]);

  const inherited = useMemo(() => inheritedFrom(resolved), [resolved]);

  async function save() {
    setSaving(true);
    setError("");
    try {
      const next = await api<Topic>(`/api/topics/${topic.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          title,
          description,
          angle: description.slice(0, 1000),
          keywords: keywords.split(",").map((item) => item.trim()).filter(Boolean),
          category_id: categoryId,
          related_category_ids: related,
          template_id: templateId || null,
          config,
        }),
      });
      onSaved(next);
      loadResolved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-4">
      {error ? <Banner tone="bad">{error}</Banner> : null}
      <section className="desk-card space-y-3 p-5">
        <h2 className="font-display text-2xl">Topic</h2>
        <div className="grid gap-3 lg:grid-cols-2">
          <label className="block text-sm">
            Title
            <input className="field mt-1" value={title} onChange={(e) => setTitle(e.target.value)} />
          </label>
          <div className="text-sm">
            Category
            <div className="mt-1"><CategoryPicker categories={categories} value={categoryId} onChange={setCategoryId} /></div>
          </div>
        </div>
        <label className="block text-sm">
          Description
          <textarea className="field mt-1 min-h-[80px]" value={description} onChange={(e) => setDescription(e.target.value)} />
        </label>
        <div className="grid gap-3 lg:grid-cols-2">
          <label className="block text-sm">
            Keywords
            <input className="field mt-1" value={keywords} onChange={(e) => setKeywords(e.target.value)} placeholder="comma separated" />
          </label>
          <label className="block text-sm">
            Video template
            <TemplateSelect value={templateId} onChange={setTemplateId} noneLabel={defaultLabel(templates)}
              templates={templates.filter((row) => row.status === "active" || row.id === templateId)} />
          </label>
        </div>
        <div className="text-sm">
          Related categories
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            {related.map((rid) => (
              <span key={rid} className="inline-flex items-center gap-1 rounded-full border border-line bg-card px-2 py-0.5 text-xs">
                {pathLabel(categories.find((row) => row.id === rid)?.path)}
                <button type="button" onClick={() => setRelated((list) => list.filter((item) => item !== rid))}>×</button>
              </span>
            ))}
            <div className="w-72">
              <CategoryPicker categories={categories} value={null} allowEmpty={false}
                onChange={(cid) => cid && cid !== categoryId && setRelated((list) => (list.includes(cid) ? list : [...list, cid]))} />
            </div>
          </div>
        </div>
      </section>

      <section className="desk-card p-5">
        <h2 className="font-display text-2xl">Production preferences</h2>
        <p className="mb-4 text-xs text-muted">
          Empty fields inherit, in order: channel defaults → category → content profile. Stories can override any field.
        </p>
        <ContentConfigForm value={config} onChange={setConfig} options={options} inherited={inherited.values} sources={inherited.sources} />
      </section>

      {resolved ? (
        <section className="desk-card p-5">
          <h2 className="font-display text-xl">Effective settings for new stories</h2>
          <p className="text-xs text-muted">As last saved. Each value shows the layer it came from.</p>
          <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
            {Object.entries(resolved.config).map(([key, value]) => (
              <div key={key} className="rounded-xl bg-black/[0.03] px-3 py-2">
                <dt className="text-[11px] uppercase tracking-wide text-muted">{key.replace(/_/g, " ")}</dt>
                <dd>
                  {Array.isArray(value) ? value.join(", ") || "–" : typeof value === "boolean" ? (value ? "On" : "Off") : String(value ?? "–")}
                  {resolved.sources[key] ? (
                    <span className="ml-1 text-[11px] text-muted">· {resolved.sources[key].kind === "template" ? "profile" : resolved.sources[key].kind}</span>
                  ) : null}
                </dd>
              </div>
            ))}
          </dl>
          {options && resolved.config.production_style ? (
            <p className="mt-2 text-xs text-muted">
              {optionLabel(options.production_styles, resolved.config.production_style)} renders with the{" "}
              {String(resolved.config.video_type || "").replace(/_/g, " ")} pipeline.
            </p>
          ) : null}
        </section>
      ) : null}

      <div className="flex gap-2">
        <PrimaryButton onClick={save} disabled={saving}>{saving ? "Saving…" : "Save configuration"}</PrimaryButton>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ history */

function HistoryTab({ topicId }: { topicId: string }) {
  const [rows, setRows] = useState<TopicHistoryRow[] | null>(null);
  useEffect(() => {
    api<TopicHistoryRow[]>(`/api/topics/${topicId}/history`).then(setRows).catch(() => setRows([]));
  }, [topicId]);
  if (!rows) return <p className="text-sm text-muted">Loading…</p>;
  if (!rows.length) return <p className="text-sm text-muted">No scripts yet. Approve a story and draft its script to start production.</p>;
  return (
    <div className="desk-card overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs uppercase tracking-wide text-muted">
          <tr className="border-b border-line">
            <th className="px-4 py-3">Script</th>
            <th className="px-3 py-3">Story</th>
            <th className="px-3 py-3">Status</th>
            <th className="px-3 py-3">Episode</th>
            <th className="px-3 py-3">Published</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.script_id} className="border-b border-line/60 last:border-0">
              <td className="px-4 py-2.5">
                <Link className="hover:underline" href={`/scripts/${row.script_id}`}>{row.title}</Link>
                <span className="ml-1 text-xs text-muted">v{row.version}</span>
              </td>
              <td className="px-3 py-2.5 text-xs">
                {row.story_id ? <Link className="hover:underline" href={`/stories/${row.story_id}`}>{row.story_title}</Link> : "–"}
              </td>
              <td className="px-3 py-2.5"><StatusBadge>{scriptStatusLabel(row.script_status)}</StatusBadge></td>
              <td className="px-3 py-2.5 text-xs">
                {row.episode_id ? <Link className="hover:underline" href={`/production/${row.episode_id}`}>{episodeStateLabel(row.episode_state)}</Link> : "–"}
              </td>
              <td className="px-3 py-2.5 text-xs">
                {row.youtube_video_id ? (
                  <a className="underline" href={`https://youtube.com/watch?v=${row.youtube_video_id}`} target="_blank" rel="noreferrer">
                    {row.published_at ? new Date(row.published_at).toLocaleDateString() : "YouTube"}
                  </a>
                ) : "–"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ------------------------------------------------------------------ analytics */

function AnalyticsTab({ topicId }: { topicId: string }) {
  const [data, setData] = useState<TopicAnalytics | null>(null);
  useEffect(() => {
    api<TopicAnalytics>(`/api/topics/${topicId}/analytics`).then(setData).catch(() => {});
  }, [topicId]);
  if (!data) return <p className="text-sm text-muted">Loading…</p>;
  const base = data.channel_baseline?.metrics.avg_views || 0;
  return (
    <div className="space-y-4">
      <section className="desk-card p-5">
        <h2 className="font-display text-2xl">Actual results</h2>
        {data.topic ? (
          <div className="mt-3 grid gap-3 sm:grid-cols-4">
            <Metric label="Videos" value={data.topic.videos} />
            <Metric label="Avg views" value={Math.round(data.topic.metrics.avg_views || 0).toLocaleString()}
              hint={base ? `${((data.topic.metrics.avg_views || 0) / base).toFixed(2)}× channel average` : undefined} />
            <Metric label="Avg viewed" value={data.topic.metrics.avg_view_percentage != null ? `${Math.round(data.topic.metrics.avg_view_percentage)}%` : "–"} />
            <Metric label="Engagement" value={data.topic.metrics.engagement_rate != null ? `${(data.topic.metrics.engagement_rate * 100).toFixed(1)}%` : "–"} />
          </div>
        ) : (
          <p className="mt-2 text-sm text-muted">No published videos with analytics yet. Snapshots are taken 24h, 72h and 7 days after upload.</p>
        )}
      </section>
      <section className="desk-card p-5">
        <h2 className="font-display text-2xl">Prediction vs. reality</h2>
        <p className="text-xs text-muted">Predicted scores are AI estimates made when the story was written. Actual views come from YouTube.</p>
        <div className="mt-3 space-y-2">
          {data.stories.length === 0 ? <p className="text-sm text-muted">No published stories yet.</p> : null}
          {data.stories.map((row) => (
            <div key={row.story_id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-black/[0.03] px-3 py-2 text-sm">
              <Link href={`/stories/${row.story_id}`} className="hover:underline">{row.title}</Link>
              <div className="flex flex-wrap gap-1.5">
                <PredictionBadge value={row.predicted_engagement} />
                {row.actual ? (
                  <ActualBadge views={row.actual.metrics.avg_views} videos={row.actual.videos} />
                ) : (
                  <span className="text-xs text-muted">awaiting analytics</span>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

function Metric({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-2xl bg-black/[0.03] p-3">
      <p className="text-[11px] uppercase tracking-wide text-muted">{label}</p>
      <p className="font-display text-3xl leading-tight">{value}</p>
      {hint ? <p className="text-xs text-muted">{hint}</p> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ automation */

function AutomationTab({ topic, onSaved }: { topic: Topic; onSaved: (topic: Topic) => void }) {
  const [value, setValue] = useState<TopicAutomation>({ ...AUTOMATION_DEFAULTS, ...(topic.automation || {}) });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    setSaving(true);
    setError("");
    try {
      onSaved(await api<Topic>(`/api/topics/${topic.id}`, { method: "PATCH", body: JSON.stringify({ automation: value }) }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save");
    } finally {
      setSaving(false);
    }
  }

  const num = (key: keyof TopicAutomation, label: string, min: number, max: number, hint: string) => (
    <label className="block text-sm">
      {label}
      <input type="number" min={min} max={max} className="field mt-1" value={value[key] as number}
        onChange={(e) => setValue({ ...value, [key]: Math.max(min, Math.min(max, Number(e.target.value) || min)) })} />
      <span className="text-xs text-muted">{hint}</span>
    </label>
  );

  return (
    <section className="desk-card space-y-4 p-5">
      {error ? <Banner tone="bad">{error}</Banner> : null}
      <label className="flex items-center gap-2 text-base font-medium">
        <input type="checkbox" checked={value.enabled} onChange={(e) => setValue({ ...value, enabled: e.target.checked })} />
        Include in daily automation
      </label>
      <p className="text-sm text-muted">
        The daily planner ranks automated topics by actual performance, trend score and freshness, keeps some slots for untested topics, and respects the
        channel caps on the <Link className="underline" href="/automation">Automation</Link> page.
      </p>
      <div className="grid gap-4 sm:grid-cols-3">
        {num("stories_per_run", "Stories per run", 1, 10, "Generated when the planner picks this topic.")}
        {num("max_stories_per_day", "Max stories per day", 1, 20, "Across manual and automatic runs.")}
        {num("frequency_days", "Run every N days", 1, 30, "Skip the topic until this many days pass.")}
      </div>
      <div className="space-y-2 text-sm">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={value.require_approval} onChange={(e) => setValue({ ...value, require_approval: e.target.checked })} />
          Stories need my approval (otherwise high-scoring, unflagged stories are approved automatically)
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={value.auto_script} onChange={(e) => setValue({ ...value, auto_script: e.target.checked })} />
          Draft scripts automatically for approved stories (needs channel auto-script on)
        </label>
      </div>
      <PrimaryButton onClick={save} disabled={saving}>{saving ? "Saving…" : "Save automation"}</PrimaryButton>
    </section>
  );
}
