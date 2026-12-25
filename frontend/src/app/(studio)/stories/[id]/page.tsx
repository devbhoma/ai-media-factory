"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useConfirm } from "@/components/ConfirmDialog";
import { Banner, GhostButton, PageHeader, PrimaryButton } from "@/components/Shell";
import { EpisodeRail } from "@/components/EpisodeRail";
import { ContentConfigForm, flagLabel, PredictionBadge, ProductionProgress, StoryStatusBadges, useContentOptions } from "@/components/content";
import { draftStoryScript, LanguageSuggestionBadge, storyAction, withDraft } from "@/components/stories";
import { TemplateSelect, TemplateThumb } from "@/components/templates";
import { api, approveStory, ConfigSource, ContentConfig, ContentTemplate, ResolvedTemplate, Story, StoryCharacter } from "@/lib/api";
import { useScriptDraftUpdates, useStoryUpdates } from "@/lib/realtime";

type Draft = {
  title: string;
  summary: string;
  concept: string;
  hook: string;
  setting: string;
  conflict: string;
  climax: string;
  ending: string;
  progression: string;
  target_audience: string;
  estimated_duration_s: number | "";
  characters: StoryCharacter[];
  config_overrides: ContentConfig;
  template_id: string;
};

function toDraft(story: Story): Draft {
  return {
    title: story.title,
    summary: story.summary || "",
    concept: story.concept || "",
    hook: story.hook || "",
    setting: story.setting || "",
    conflict: story.conflict || "",
    climax: story.climax || "",
    ending: story.ending || "",
    progression: (story.progression || []).join("\n"),
    target_audience: story.target_audience || "",
    estimated_duration_s: story.estimated_duration_s ?? "",
    characters: story.characters || [],
    config_overrides: story.config_overrides || {},
    template_id: story.template_id || "",
  };
}

const CHECK_LABELS: Record<string, string> = {
  hook_fast: "Hook grabs attention in 2 seconds",
  places_ok: "At most two places",
  one_lesson: "One clear lesson or payoff",
  kid_safe: "Safe for kids",
  drawable: "Uses only what the animation can draw",
  on_cast: "Uses the series cast",
  original: "Original idea",
  on_brief: "Tells the story the topic asked for",
};

export default function StoryDetailPage() {
  const { id } = useParams<{ id: string }>();
  const options = useContentOptions();
  const [story, setStory] = useState<Story | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [dirty, setDirty] = useState(false);
  const [guidance, setGuidance] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, confirmDialog] = useConfirm();

  const load = useCallback(async () => {
    const next = await api<Story>(`/api/stories/${id}`);
    setStory(next);
    setDraft(toDraft(next));
    setDirty(false);
  }, [id]);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [load]);

  useStoryUpdates({
    onStory: (payload) => {
      if (payload.story.id === id && !dirty) load().catch(() => {});
    },
  });

  useScriptDraftUpdates({
    onRun: (run) => {
      if (run.story_id !== id) return;
      setStory((current) => (current ? withDraft(current, run) : current));
      if (run.status === "completed") {
        setMessage("Script drafted. Open it to review the scenes.");
        load().catch(() => {});
      }
      if (run.status === "failed") load().catch(() => {});
    },
    onResync: () => load().catch(() => {}),
  });

  // Fallback when the live connection is down.
  const drafting = story?.production.stage === "scripting";
  useEffect(() => {
    if (!drafting) return;
    const timer = setInterval(() => {
      api<Story>(`/api/stories/${id}`).then((next) => setStory((current) => (current ? { ...current, production: next.production } : next))).catch(() => {});
    }, 5000);
    return () => clearInterval(timer);
  }, [drafting, id]);

  async function startDraft() {
    if (!story) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const run = await draftStoryScript(story.id);
      setStory((current) => (current ? withDraft(current, run) : current));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the script draft");
    } finally {
      setBusy(false);
    }
  }

  const update = (patch: Partial<Draft>) => {
    setDraft((current) => (current ? { ...current, ...patch } : current));
    setDirty(true);
  };

  const inherited = useMemo(() => {
    const values: ContentConfig = {};
    const sources: Record<string, ConfigSource> = {};
    (story?.resolved_config?.layers || []).forEach((layer) => {
      if (layer.kind === "story" || layer.kind === "request") return;
      Object.entries(layer.values || {}).forEach(([key, value]) => {
        if (value === null || value === undefined || (Array.isArray(value) && !value.length)) return;
        (values as Record<string, unknown>)[key] = value;
        sources[key] = { kind: layer.kind as ConfigSource["kind"], name: layer.name };
      });
    });
    return { values, sources };
  }, [story]);

  async function run(label: string, task: () => Promise<unknown>, done?: string) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await task();
      if (done) setMessage(done);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : `${label} failed`);
    } finally {
      setBusy(false);
    }
  }

  async function confirmed(action: "reject" | "archive") {
    if (!story) return;
    const ok = await confirm({
      title: action === "reject" ? "Reject this story?" : "Archive this story?",
      message:
        action === "reject"
          ? "Rejected stories won't be scripted. You can restore it later."
          : "Archived stories are hidden from the library. You can restore it later.",
      confirmLabel: action === "reject" ? "Reject" : "Archive",
      tone: "danger",
    });
    if (!ok) return;
    await run(action === "reject" ? "Reject" : "Archive", () => storyAction(story, action));
  }

  function save() {
    if (!draft) return;
    return run("Save", () =>
      api(`/api/stories/${id}`, {
        method: "PATCH",
        body: JSON.stringify({
          ...draft,
          progression: draft.progression.split("\n").map((line) => line.trim()).filter(Boolean),
          estimated_duration_s: draft.estimated_duration_s === "" ? null : Number(draft.estimated_duration_s),
          characters: draft.characters.filter((c) => c.name.trim()),
          template_id: draft.template_id || null,
        }),
      }), "Story saved.");
  }

  if (!story || !draft) return error ? <Banner tone="bad">{error}</Banner> : <p className="text-muted">Loading story…</p>;

  const editable = ["not_scripted", "script_rejected", "script_failed"].includes(story.production.stage);
  const canRegenerate = story.status === "draft" || story.status === "rejected";

  return (
    <div>
      <p className="mb-2 text-sm">
        <Link className="text-muted underline" href={`/topics/${story.topic_id}?tab=stories`}>← {story.topic_title || "Topic"}</Link>
        <span className="mx-2 text-muted">·</span>
        <Link className="text-muted underline" href="/stories">Stories library</Link>
      </p>
      <EpisodeRail kind="story" id={id} active="story" />
      <PageHeader
        kicker={`Story · ${story.source === "ai" ? `AI (${story.gen_model || "template"})` : story.source}`}
        title={story.title}
        action={
          <>
            {story.status === "draft" || story.status === "rejected" ? (
              <>
                <PrimaryButton disabled={busy || dirty} onClick={() => run("Approve", () => approveStory(story.id, true), "Approved. Drafting the script.")}>
                  Approve &amp; draft script
                </PrimaryButton>
                <GhostButton disabled={busy || dirty} onClick={() => run("Approve", () => storyAction(story, "approve"), "Approved.")}>Approve only</GhostButton>
              </>
            ) : null}
            {story.status === "approved" && (story.production.stage === "not_scripted" || story.production.stage === "script_failed") ? (
              <PrimaryButton disabled={busy || dirty} onClick={startDraft}>
                {story.production.stage === "script_failed" ? "Retry script" : "Draft script"}
              </PrimaryButton>
            ) : null}
            {story.production.script_id ? (
              <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm hover:border-ink/40" href={`/scripts/${story.production.script_id}`}>
                Open script →
              </Link>
            ) : null}
            {story.status === "draft" ? (
              <GhostButton disabled={busy} onClick={() => confirmed("reject")}>Reject</GhostButton>
            ) : null}
            {story.status === "archived" || story.status === "rejected" ? (
              <GhostButton disabled={busy} onClick={() => run("Restore", () => storyAction(story, "restore"))}>Restore</GhostButton>
            ) : (
              <GhostButton disabled={busy} onClick={() => confirmed("archive")}>Archive</GhostButton>
            )}
          </>
        }
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}
      {story.config_overrides?.language === "en" ? (
        <Banner>
          <LanguageSuggestionBadge story={story} />{" "}
          {story.score_breakdown?.language_suggestion?.reason || "This story may work better in English than Hindi."}
        </Banner>
      ) : null}
      <ProductionProgress story={story} busy={busy || dirty} onDraft={story.status === "approved" ? startDraft : undefined} />
      {story.quality_flags.length ? (
        <Banner>
          {story.quality_flags.map(flagLabel).join(" · ")}
          {story.quality_flags.some((flag) => flag.startsWith("copyright:") || flag.startsWith("incomplete:"))
            ? ". Fix these before approving."
            : ""}
        </Banner>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
        <div className="space-y-4">
          <section className="desk-card space-y-3 p-5">
            <div className="flex items-center justify-between">
              <h2 className="font-display text-2xl">Story</h2>
              {!editable ? <span className="text-xs text-muted">Locked while its script is in production.</span> : null}
            </div>
            <fieldset disabled={!editable} className="space-y-3">
              <Field label="Title"><input className="field" maxLength={100} value={draft.title} onChange={(e) => update({ title: e.target.value })} /></Field>
              <Field label="Hook (first 2 seconds)"><input className="field" value={draft.hook} onChange={(e) => update({ hook: e.target.value })} /></Field>
              <Field label="Summary"><textarea className="field min-h-[80px]" value={draft.summary} onChange={(e) => update({ summary: e.target.value })} /></Field>
              <Field label="Concept"><textarea className="field min-h-[60px]" value={draft.concept} onChange={(e) => update({ concept: e.target.value })} /></Field>
              <Field label="Setting"><input className="field" value={draft.setting} onChange={(e) => update({ setting: e.target.value })} /></Field>
              <Field label="Story progression (one beat per line)">
                <textarea className="field min-h-[100px]" value={draft.progression} onChange={(e) => update({ progression: e.target.value })} />
              </Field>
              <div className="grid gap-3 sm:grid-cols-3">
                <Field label="Conflict"><textarea className="field min-h-[70px]" value={draft.conflict} onChange={(e) => update({ conflict: e.target.value })} /></Field>
                <Field label="Climax"><textarea className="field min-h-[70px]" value={draft.climax} onChange={(e) => update({ climax: e.target.value })} /></Field>
                <Field label="Ending / twist"><textarea className="field min-h-[70px]" value={draft.ending} onChange={(e) => update({ ending: e.target.value })} /></Field>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Target audience"><input className="field" value={draft.target_audience} onChange={(e) => update({ target_audience: e.target.value })} /></Field>
                <Field label="Estimated duration (s)">
                  <input type="number" min={10} max={3600} className="field" value={draft.estimated_duration_s}
                    onChange={(e) => update({ estimated_duration_s: e.target.value === "" ? "" : Number(e.target.value) })} />
                </Field>
              </div>
            </fieldset>
          </section>

          <section className="desk-card space-y-3 p-5">
            <h2 className="font-display text-2xl">Characters</h2>
            <p className="text-xs text-muted">The script keeps these names, roles and looks consistent in every scene.</p>
            <fieldset disabled={!editable} className="space-y-2">
              {draft.characters.map((character, index) => (
                <div key={index} className="grid gap-2 rounded-2xl bg-black/[0.03] p-3 sm:grid-cols-[1fr_1fr_2fr_auto]">
                  <input className="field text-sm" placeholder="Name" value={character.name}
                    onChange={(e) => update({ characters: draft.characters.map((c, i) => (i === index ? { ...c, name: e.target.value } : c)) })} />
                  <select className="field text-sm" value={character.kind || ""}
                    onChange={(e) => update({ characters: draft.characters.map((c, i) => (i === index ? { ...c, kind: e.target.value } : c)) })}>
                    <option value="">Kind…</option>
                    {(options?.character_types || []).filter((item) => !["auto", "none"].includes(item.id)).map((item) => (
                      <option key={item.id} value={item.id}>{item.label}</option>
                    ))}
                  </select>
                  <input className="field text-sm" placeholder="Look & personality" value={character.description || ""}
                    onChange={(e) => update({ characters: draft.characters.map((c, i) => (i === index ? { ...c, description: e.target.value } : c)) })} />
                  <button type="button" className="text-sm text-muted hover:text-bad"
                    onClick={() => update({ characters: draft.characters.filter((_, i) => i !== index) })}>Remove</button>
                </div>
              ))}
              {draft.characters.length < 6 ? (
                <GhostButton type="button" className="text-xs" onClick={() => update({ characters: [...draft.characters, { name: "", kind: "", description: "", role: "supporting" }] })}>
                  + Add character
                </GhostButton>
              ) : null}
            </fieldset>
          </section>

          <StoryTemplateSection story={story} value={draft.template_id} disabled={!editable}
            onChange={(template_id) => update({ template_id })} />

          <section className="desk-card p-5">
            <h2 className="font-display text-2xl">Production overrides</h2>
            <p className="mb-3 text-xs text-muted">Only for this story. Empty fields use the topic&apos;s effective settings.</p>
            <ContentConfigForm value={draft.config_overrides} onChange={(next) => update({ config_overrides: next })}
              options={options} inherited={inherited.values} sources={inherited.sources} compact />
          </section>

          {editable ? (
            <div className="sticky bottom-3 flex gap-2">
              <PrimaryButton disabled={!dirty || busy} onClick={save}>{busy ? "Working…" : "Save story"}</PrimaryButton>
              {dirty ? <GhostButton onClick={() => { setDraft(toDraft(story)); setDirty(false); }}>Discard changes</GhostButton> : null}
            </div>
          ) : null}
        </div>

        <aside className="space-y-4">
          <section className="desk-card space-y-2 p-4">
            <StoryStatusBadges story={story} />
            <div className="pt-1">
              {story.source === "ai" ? <PredictionBadge value={story.predicted_engagement} /> : null}
            </div>
            <dl className="space-y-1.5 pt-1 text-sm">
              <Row label="Priority">{Math.round(story.priority_score)}</Row>
              <Row label="Originality">{Math.round(story.originality_score * 100)}%</Row>
              {story.similar_to_id ? (
                <Row label="Closest story"><Link className="underline" href={`/stories/${story.similar_to_id}`}>open</Link></Row>
              ) : null}
              <Row label="Nature">{story.content_nature || "–"}</Row>
              <Row label="Generation cost">${story.gen_cost_usd.toFixed(4)}</Row>
              <Row label="Prompt">{story.prompt_version || "–"}</Row>
              {story.approved_at ? <Row label="Approved">{new Date(story.approved_at).toLocaleString()}</Row> : null}
            </dl>
            {story.score_breakdown?.review ? (
              <div className="rounded-xl bg-black/[0.03] p-3 text-xs">
                <p className="font-medium">Checklist review · {Math.round(story.score_breakdown.review.score)}/100</p>
                <ul className="mt-1 space-y-0.5">
                  {Object.entries(story.score_breakdown.review.checks).map(([name, ok]) => (
                    <li key={name} className={ok ? "text-good" : "text-bad"}>{ok ? "✓" : "✗"} {CHECK_LABELS[name] || name.replace(/_/g, " ")}</li>
                  ))}
                </ul>
                {story.score_breakdown.review.note ? <p className="mt-1 text-muted">{story.score_breakdown.review.note}</p> : null}
              </div>
            ) : null}
            {Object.keys(story.score_breakdown || {}).length ? (
              <details className="pt-1 text-xs text-muted">
                <summary className="cursor-pointer">How the priority was scored</summary>
                <ul className="mt-1 space-y-0.5">
                  {Object.entries(story.score_breakdown).map(([key, value]) => (
                    <li key={key}>{key.replace(/_/g, " ")}: {typeof value === "object" && value !== null ? JSON.stringify(value) : String(value)}</li>
                  ))}
                </ul>
              </details>
            ) : null}
            <p className="pt-1 text-[11px] text-muted">Predictions are AI estimates. Real results appear in Analytics after publishing.</p>
          </section>

          {canRegenerate ? (
            <section className="desk-card space-y-2 p-4">
              <h3 className="font-display text-xl">Regenerate</h3>
              <p className="text-xs text-muted">Replaces this idea with a fresh one under the same topic. Edits are lost.</p>
              <input className="field text-sm" placeholder="Optional guidance" value={guidance} onChange={(e) => setGuidance(e.target.value)} />
              <GhostButton disabled={busy} onClick={() => run("Regenerate", () => api(`/api/stories/${id}/regenerate`, {
                method: "POST", body: JSON.stringify({ guidance }),
              }), "Regenerated.")}>
                Regenerate story
              </GhostButton>
            </section>
          ) : null}
        </aside>
      </div>
      {confirmDialog}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-xs uppercase tracking-wide text-muted">
      {label}
      <div className="mt-1 text-sm normal-case tracking-normal text-ink">{children}</div>
    </label>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-2">
      <dt className="text-muted">{label}</dt>
      <dd className="text-right">{children}</dd>
    </div>
  );
}

/** The story's video template: what it uses now and why, and a picker to choose another for this story only. */
function StoryTemplateSection({ story, value, disabled, onChange }: {
  story: Story;
  value: string;
  disabled: boolean;
  onChange: (id: string) => void;
}) {
  const [templates, setTemplates] = useState<ContentTemplate[]>([]);
  const [inherited, setInherited] = useState<ResolvedTemplate | null>(null);

  useEffect(() => {
    api<ContentTemplate[]>("/api/templates?kind=template").then(setTemplates).catch(() => {});
  }, []);
  useEffect(() => {
    // What the story gets without a choice of its own (topic, series or channel default).
    api<ResolvedTemplate>(`/api/templates/resolve?topic_id=${story.topic_id}`).then(setInherited).catch(() => {});
  }, [story.topic_id]);

  const chosen = templates.find((row) => row.id === value) || null;
  const shown = chosen || inherited?.template || null;
  const reason = chosen ? "Chosen for this story" : inherited?.reason || "";
  const noneLabel = inherited?.template ? `Same as the topic: ${inherited.template.name}` : "Same as the topic";

  return (
    <section className="desk-card p-5">
      <h2 className="font-display text-2xl">Video template</h2>
      <p className="mb-3 text-xs text-muted">The look of this story&apos;s video. Leave it as the topic&apos;s unless this story needs a different style.</p>
      <div className="flex gap-4">
        {shown ? <div className="w-24 shrink-0"><TemplateThumb template={shown} /></div> : null}
        <div className="min-w-0 flex-1 space-y-2 text-sm">
          {shown ? (
            <p><strong>{shown.name}</strong>{reason ? <span className="text-muted"> · {reason}</span> : null}</p>
          ) : null}
          {shown?.description ? <p className="text-muted">{shown.description}</p> : null}
          <label className="block max-w-md text-sm">
            Template for this story
            <TemplateSelect value={value} onChange={onChange} noneLabel={noneLabel} disabled={disabled}
              templates={templates.filter((row) => row.status === "active" || row.id === value)} />
          </label>
          {disabled ? <p className="text-xs text-muted">Locked while the story&apos;s script is in production.</p> : null}
        </div>
      </div>
    </section>
  );
}
