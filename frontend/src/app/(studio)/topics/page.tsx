"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Banner, EmptyState, GhostButton, PageHeader, PrimaryButton, StatusBadge, VIDEO_TYPE_LABELS, WorkflowBar } from "@/components/Shell";
import { api, Topic, VideoType } from "@/lib/api";
import { useResearchUpdates } from "@/lib/realtime";

const PIPELINE_HINTS: Record<string, string> = {
  "2d_animated": "Articulated 2D characters walking, gesturing & lip-syncing in living animated environments.",
  "3d_animated": "3D perspective worlds with directional lighting, volumetric characters, lip sync & orbiting 3D camera.",
  cartoon: "Exaggerated squash-and-stretch cartoon animation, expressive reactions & comic FX.",
  image_to_video: "Original story keyframes animated with 2.5D depth parallax, particles & camera motion.",
  motion_graphics: "Animated diagrams, geometric scenes, orbital visuals & kinetic pacing.",
  image_based: "Original AI-illustrated scenes with smooth Ken Burns camera motion.",
  hybrid: "Combines 2D animated character scenes, image-to-video reveals & motion graphics.",
  auto: "Automatically selects the best dedicated pipeline for the topic.",
};

const DECISIONS: Record<string, string> = {
  strong: "Strong candidate",
  review: "Review",
  weak: "Weak signal",
  hard_to_produce: "Hard to produce",
};

const SERIES_LABELS: Record<string, string> = {
  what_if: "What If",
  ai_comedy: "AI comedy",
  science_facts: "Science and facts",
  mystery: "Mystery",
  puzzles: "Puzzles",
  future: "Future worlds",
  gaming: "Gaming",
  strange_facts: "Strange facts",
  funny_situations: "Funny situations",
};

function seriesLabel(series: string) {
  return SERIES_LABELS[series] || series.replace(/_/g, " ");
}

export default function TopicsPage() {
  const router = useRouter();
  const [topics, setTopics] = useState<Topic[]>([]);
  const [statusFilter, setStatusFilter] = useState<"active" | "new" | "accepted" | "scripted" | "dismissed">("active");
  const [series, setSeries] = useState("all");
  const [queryText, setQueryText] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newSeries, setNewSeries] = useState("what_if");
  const [newAngle, setNewAngle] = useState("");
  const [submitting, setSubmitting] = useState(false);

  // Pre-draft video configuration chosen BEFORE script generation
  const [draftVideoType, setDraftVideoType] = useState<VideoType>("2d_animated");
  const [draftAspect, setDraftAspect] = useState<"9:16" | "16:9" | "1:1">("9:16");
  const [draftShowSubtitles, setDraftShowSubtitles] = useState(false);
  const [draftShowTitle, setDraftShowTitle] = useState(false);
  const [draftShowOnScreen, setDraftShowOnScreen] = useState(false);

  const load = useCallback(async () => {
    const params = new URLSearchParams({ limit: "300" });
    if (statusFilter !== "active") params.set("status", statusFilter);
    setTopics(await api<Topic[]>(`/api/topics?${params.toString()}`));
  }, [statusFilter]);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [load]);

  useResearchUpdates({
    onSnapshot: (_snapshot, type) => {
      if (type === "research.completed") {
        load().catch(() => {});
      }
    },
    onResync: () => {
      load().catch(() => {});
    },
  });

  async function act(id: string, action: "accept" | "dismiss") {
    setError("");
    setMessage("");
    try {
      await api(`/api/topics/${id}/${action}`, { method: "POST" });
      await load();
      if (action === "accept") {
        setMessage("Topic accepted. You can draft a script for it now.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update the topic");
    }
  }

  async function quickDraft(topicId: string) {
    setError("");
    try {
      await api(`/api/topics/${topicId}/script-drafts`, {
        method: "POST",
        body: JSON.stringify({
          video_type: draftVideoType,
          render_config: {
            video_type: draftVideoType,
            aspect_ratio: draftAspect,
            show_subtitles: draftShowSubtitles,
            show_title: draftShowTitle,
            show_on_screen_text: draftShowOnScreen,
          },
        }),
      });
      router.push("/scripts");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not queue draft");
    }
  }

  async function createTopic(event: React.FormEvent) {
    event.preventDefault();
    if (!newTitle.trim()) return;
    setSubmitting(true);
    setError("");
    setMessage("");
    try {
      await api<Topic>("/api/topics", {
        method: "POST",
        body: JSON.stringify({ title: newTitle.trim(), series: newSeries, angle: newAngle.trim() }),
      });
      setNewTitle("");
      setNewAngle("");
      setAdding(false);
      setMessage("Custom topic added and accepted.");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create topic");
    } finally {
      setSubmitting(false);
    }
  }

  const filtered = topics.filter((topic) => {
    if (series !== "all" && topic.series !== series) return false;
    if (queryText.trim()) {
      const needle = queryText.toLowerCase();
      return topic.title.toLowerCase().includes(needle) || (topic.angle || "").toLowerCase().includes(needle);
    }
    return true;
  });

  return (
    <div>
      <PageHeader
        kicker="Step 1 · Discovery"
        title="Topics & ideas"
        subtitle="Accept strong topics from the catalog or add your own custom story idea to start scripting."
        action={
          <>
            <PrimaryButton onClick={() => setAdding((v) => !v)}>{adding ? "Close form" : "+ Add custom topic"}</PrimaryButton>
            <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm hover:border-ink/40" href="/scripts">
              Go to Scripts →
            </Link>
          </>
        }
      />
      <WorkflowBar activeStep={1} />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}

      {adding ? (
        <form onSubmit={createTopic} className="desk-card mb-5 space-y-3 p-5">
          <h2 className="font-display text-2xl">Add a custom topic</h2>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block text-sm sm:col-span-2">
              Topic title
              <input
                className="field mt-1"
                required
                minLength={3}
                placeholder="e.g. What If Gravity Turned Off at School?"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
              />
            </label>
            <label className="block text-sm">
              Category
              <select className="field mt-1" value={newSeries} onChange={(e) => setNewSeries(e.target.value)}>
                {Object.entries(SERIES_LABELS).map(([id, label]) => (
                  <option key={id} value={id}>{label}</option>
                ))}
              </select>
            </label>
          </div>
          <label className="block text-sm">
            Angle / visual idea (optional)
            <input
              className="field mt-1"
              placeholder="e.g. 2D stick-figure comedy where insults turn into stepping stones"
              value={newAngle}
              onChange={(e) => setNewAngle(e.target.value)}
            />
          </label>
          <div className="flex gap-2">
            <PrimaryButton type="submit" disabled={submitting}>{submitting ? "Adding…" : "Save & accept topic"}</PrimaryButton>
            <GhostButton type="button" onClick={() => setAdding(false)}>Cancel</GhostButton>
          </div>
        </form>
      ) : null}

      <section className="desk-card mb-4 space-y-3 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-muted">Pre-Draft Production Setup</p>
            <p className="text-xs text-muted">Select your video type and text overlay options before generating a story &amp; script.</p>
          </div>
          <StatusBadge tone="accent">{VIDEO_TYPE_LABELS[draftVideoType] || draftVideoType}</StatusBadge>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <label className="block text-xs uppercase tracking-wide text-muted">
            Video Type
            <select
              className="field mt-1 text-sm normal-case"
              value={draftVideoType}
              onChange={(e) => setDraftVideoType(e.target.value as VideoType)}
            >
              <option value="2d_animated">Full 2D Animated</option>
              <option value="3d_animated">Full 3D Animated</option>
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
              <option value="9:16">9:16 Vertical (Shorts)</option>
              <option value="16:9">16:9 Landscape</option>
              <option value="1:1">1:1 Square</option>
            </select>
          </label>
          <div className="flex flex-col justify-center gap-1.5 text-xs">
            <span className="uppercase tracking-wide text-muted">Optional Text Overlays (Off by default)</span>
            <div className="flex flex-wrap gap-3 pt-1 text-sm">
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={draftShowSubtitles} onChange={(e) => setDraftShowSubtitles(e.target.checked)} />
                Subtitles
              </label>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={draftShowTitle} onChange={(e) => setDraftShowTitle(e.target.checked)} />
                Title
              </label>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={draftShowOnScreen} onChange={(e) => setDraftShowOnScreen(e.target.checked)} />
                On-screen text
              </label>
            </div>
          </div>
        </div>
        <p className="text-xs text-muted">{PIPELINE_HINTS[draftVideoType]}</p>
      </section>

      <div className="desk-card mb-4 grid gap-3 p-4 sm:grid-cols-3">
        <label className="block text-xs uppercase tracking-wide text-muted">
          Search
          <input
            className="field mt-1 text-sm normal-case"
            placeholder="Filter by title or angle…"
            value={queryText}
            onChange={(e) => setQueryText(e.target.value)}
          />
        </label>
        <label className="block text-xs uppercase tracking-wide text-muted">
          Status
          <select
            className="field mt-1 text-sm normal-case"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as typeof statusFilter)}
          >
            <option value="active">All active ({topics.length})</option>
            <option value="new">New</option>
            <option value="accepted">Accepted (ready to draft)</option>
            <option value="scripted">Scripted</option>
            <option value="dismissed">Dismissed</option>
          </select>
        </label>
        <label className="block text-xs uppercase tracking-wide text-muted">
          Category
          <select className="field mt-1 text-sm normal-case" value={series} onChange={(e) => setSeries(e.target.value)}>
            <option value="all">All categories</option>
            {Array.from(new Set(topics.map((t) => t.series))).map((item) => (
              <option key={item} value={item}>{seriesLabel(item)}</option>
            ))}
          </select>
        </label>
      </div>

      <div className="space-y-3">
        {filtered.length === 0 ? (
          <EmptyState
            title="No matching topics"
            description="Adjust your search or status filter, or add a custom topic above."
          />
        ) : null}
        {filtered.map((topic) => (
          <article key={topic.id} className="desk-card grid gap-4 p-4 sm:grid-cols-[88px_1fr]">
            <div>
              <p className="font-display text-4xl leading-none">{Math.round(topic.latest_score || 0)}</p>
              <p className="mt-1 text-xs uppercase tracking-wide text-muted">{DECISIONS[topic.decision || ""] || topic.status}</p>
            </div>
            <div>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-lg font-semibold">{topic.title}</h2>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    <StatusBadge>{seriesLabel(topic.series)}</StatusBadge>
                    <StatusBadge tone={topic.status === "accepted" ? "good" : topic.status === "scripted" ? "accent" : "neutral"}>
                      {topic.status}
                    </StatusBadge>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  {topic.status === "new" ? (
                    <>
                      <GhostButton onClick={() => act(topic.id, "dismiss")}>Dismiss</GhostButton>
                      <PrimaryButton onClick={() => act(topic.id, "accept")}>Accept</PrimaryButton>
                    </>
                  ) : null}
                  {topic.status === "accepted" ? (
                    <PrimaryButton onClick={() => quickDraft(topic.id)}>Draft script →</PrimaryButton>
                  ) : null}
                </div>
              </div>
              <p className="mt-2 text-sm">{topic.angle}</p>
              <button className="mt-2 text-xs text-muted underline" type="button" onClick={() => setOpen(open === topic.id ? null : topic.id)}>
                {open === topic.id ? "Hide breakdown" : "Score & sources"}
              </button>
              {open === topic.id ? (
                <div className="mt-2 text-xs text-muted">
                  <p>
                    Momentum {topic.breakdown.momentum} · Interest {topic.breakdown.audience_interest} · Competition{" "}
                    {topic.breakdown.competition} · Originality {topic.breakdown.originality} · Feasibility{" "}
                    {topic.breakdown.feasibility}
                  </p>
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
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
