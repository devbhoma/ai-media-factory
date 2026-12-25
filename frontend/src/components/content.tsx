"use client";

import { useEffect, useMemo, useState } from "react";
import { StatusBadge } from "@/components/Shell";
import { api, Category, ConfigSource, ContentConfig, ContentOptions, Option, Story, StoryDraftAttempt, StoryRun, StoryStage } from "@/lib/api";

/* ------------------------------------------------------------------ shared data */

let optionsCache: Promise<ContentOptions> | null = null;

export function useContentOptions(): ContentOptions | null {
  const [options, setOptions] = useState<ContentOptions | null>(null);
  useEffect(() => {
    optionsCache = optionsCache || api<ContentOptions>("/api/content-options");
    optionsCache.then(setOptions).catch(() => {
      optionsCache = null;
    });
  }, []);
  return options;
}

export function useCategories(includeArchived = false) {
  const [categories, setCategories] = useState<Category[]>([]);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  useEffect(() => {
    api<Category[]>(`/api/categories${includeArchived ? "?include_archived=true" : ""}`)
      .then(setCategories)
      .catch((err) => setError(err.message));
  }, [includeArchived, version]);
  return { categories, error, reload: () => setVersion((v) => v + 1) };
}

export function optionLabel(list: Option[] | undefined, id: string | null | undefined) {
  if (!id) return "";
  return list?.find((item) => item.id === id)?.label || id.replace(/_/g, " ");
}

export function pathLabel(path: string[] | undefined) {
  return path && path.length ? path.join(" › ") : "Uncategorised";
}

/* ------------------------------------------------------------------ category picker */

export function CategoryPicker({
  categories,
  value,
  onChange,
  placeholder = "Search categories…",
  allowEmpty = true,
  emptyLabel = "Choose a category",
}: {
  categories: Category[];
  value: string | null;
  onChange: (id: string | null) => void;
  placeholder?: string;
  allowEmpty?: boolean;
  emptyLabel?: string;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const selected = categories.find((row) => row.id === value);
  const matches = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const active = categories.filter((row) => row.status === "active");
    if (!needle) return active.filter((row) => row.depth <= 1).slice(0, 60);
    return active.filter((row) => row.path.join(" ").toLowerCase().includes(needle)).slice(0, 60);
  }, [categories, query]);

  return (
    <div className="relative">
      <button
        type="button"
        className="field flex items-center justify-between gap-2 text-left text-sm"
        onClick={() => setOpen((v) => !v)}
      >
        <span className={selected ? "" : "text-muted"}>{selected ? pathLabel(selected.path) : emptyLabel}</span>
        <span className="text-xs text-muted">{open ? "▲" : "▼"}</span>
      </button>
      {open ? (
        <div className="absolute z-20 mt-1 w-full rounded-2xl border border-line bg-card p-2 shadow-xl">
          <input
            autoFocus
            className="field mb-2 text-sm"
            placeholder={placeholder}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <ul className="max-h-72 overflow-y-auto text-sm">
            {allowEmpty ? (
              <li>
                <button
                  type="button"
                  className="w-full rounded-lg px-2 py-1.5 text-left text-muted hover:bg-black/5"
                  onClick={() => {
                    onChange(null);
                    setOpen(false);
                  }}
                >
                  No category
                </button>
              </li>
            ) : null}
            {matches.map((row) => (
              <li key={row.id}>
                <button
                  type="button"
                  className={`w-full rounded-lg px-2 py-1.5 text-left hover:bg-black/5 ${row.id === value ? "bg-accent/10" : ""}`}
                  onClick={() => {
                    onChange(row.id);
                    setOpen(false);
                    setQuery("");
                  }}
                >
                  <span className="text-muted">{row.path.slice(0, -1).join(" › ")}{row.depth ? " › " : ""}</span>
                  <span className="font-medium">{row.name}</span>
                </button>
              </li>
            ))}
            {matches.length === 0 ? <li className="px-2 py-1.5 text-muted">No match. Add it on the Categories page.</li> : null}
          </ul>
          {!query ? <p className="px-2 pt-1 text-[11px] text-muted">Type to search all {categories.length} categories.</p> : null}
        </div>
      ) : null}
    </div>
  );
}

/**
 * Pick a category level by level (category → subcategory → …), or jump straight to one by search.
 * The value is the deepest category chosen.
 */
export function CategoryCascade({
  categories,
  value,
  onChange,
}: {
  categories: Category[];
  value: string | null;
  onChange: (id: string | null) => void;
}) {
  const byId = useMemo(() => new Map(categories.map((row) => [row.id, row])), [categories]);
  const children = useMemo(() => {
    const map = new Map<string | null, Category[]>();
    categories
      .filter((row) => row.status === "active")
      .forEach((row) => {
        const list = map.get(row.parent_id) || [];
        list.push(row);
        map.set(row.parent_id, list);
      });
    map.forEach((list) => list.sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name)));
    return map;
  }, [categories]);

  const chain: Category[] = [];
  let current = value ? byId.get(value) : undefined;
  while (current) {
    chain.unshift(current);
    current = current.parent_id ? byId.get(current.parent_id) : undefined;
  }

  const levels: Array<{ parent: string | null; selected: string }> = [{ parent: null, selected: chain[0]?.id || "" }];
  chain.forEach((row, i) => {
    if ((children.get(row.id) || []).length) levels.push({ parent: row.id, selected: chain[i + 1]?.id || "" });
  });

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        {levels.map((level, i) => (
          <select
            key={`${level.parent}-${i}`}
            className="field w-auto min-w-[200px] flex-1 text-sm"
            value={level.selected}
            onChange={(e) => onChange(e.target.value || level.parent)}
          >
            <option value="">{i === 0 ? "Choose a category…" : "Any subcategory (optional)"}</option>
            {(children.get(level.parent) || []).map((row) => (
              <option key={row.id} value={row.id}>
                {row.name}
                {(children.get(row.id) || []).length ? " ›" : ""}
              </option>
            ))}
          </select>
        ))}
      </div>
      <div className="max-w-md">
        <CategoryPicker categories={categories} value={null} allowEmpty={false} onChange={onChange}
          placeholder="Type a category name…" emptyLabel="…or search all categories" />
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ config form */

const SOURCE_LABELS: Record<ConfigSource["kind"], string> = {
  default: "default",
  channel: "channel",
  category: "category",
  template: "profile",
  topic: "idea",
  story: "story",
  request: "request",
};

function Inherited({ source }: { source?: ConfigSource }) {
  if (!source) return null;
  return (
    <span className="ml-1 text-[10px] normal-case tracking-normal text-muted">
      from {SOURCE_LABELS[source.kind] || source.kind}
      {source.name && source.kind !== "default" ? `: ${source.name}` : ""}
    </span>
  );
}

function SelectField({
  label,
  value,
  options,
  onChange,
  inherited,
  source,
}: {
  label: string;
  value: string | null | undefined;
  options: Option[];
  onChange: (value: string | null) => void;
  inherited?: string | null;
  source?: ConfigSource;
}) {
  return (
    <label className="block text-xs uppercase tracking-wide text-muted">
      {label}
      {!value ? <Inherited source={source} /> : null}
      <select className="field mt-1 text-sm normal-case" value={value || ""} onChange={(e) => onChange(e.target.value || null)}>
        <option value="">{inherited ? `Inherit (${optionLabel(options, inherited)})` : "Inherit / not set"}</option>
        {options.map((item) => (
          <option key={item.id} value={item.id}>
            {item.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function MultiChips({
  label,
  values,
  options,
  onChange,
  inherited,
  source,
}: {
  label: string;
  values: string[] | null | undefined;
  options: Option[];
  onChange: (values: string[] | null) => void;
  inherited?: string[] | null;
  source?: ConfigSource;
}) {
  const current = values || [];
  return (
    <div className="text-xs uppercase tracking-wide text-muted">
      {label}
      {!current.length ? <Inherited source={source} /> : null}
      <div className="mt-1 flex flex-wrap gap-1.5 normal-case tracking-normal">
        {options.map((item) => {
          const on = current.includes(item.id);
          const fromParent = !current.length && (inherited || []).includes(item.id);
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                const next = on ? current.filter((id) => id !== item.id) : [...current, item.id];
                onChange(next.length ? next : null);
              }}
              className={`rounded-full border px-2.5 py-1 text-xs transition ${
                on
                  ? "border-accent bg-accent/10 text-ink"
                  : fromParent
                    ? "border-dashed border-ink/30 text-ink/70"
                    : "border-line bg-card text-muted hover:border-ink/40"
              }`}
            >
              {item.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function TriState({
  label,
  value,
  onChange,
  inherited,
  source,
}: {
  label: string;
  value: boolean | null | undefined;
  onChange: (value: boolean | null) => void;
  inherited?: boolean | null;
  source?: ConfigSource;
}) {
  const shown = value === null || value === undefined ? "" : value ? "on" : "off";
  return (
    <label className="block text-xs uppercase tracking-wide text-muted">
      {label}
      {shown === "" ? <Inherited source={source} /> : null}
      <select
        className="field mt-1 text-sm normal-case"
        value={shown}
        onChange={(e) => onChange(e.target.value === "" ? null : e.target.value === "on")}
      >
        <option value="">
          {inherited === undefined || inherited === null ? "Inherit" : `Inherit (${inherited ? "on" : "off"})`}
        </option>
        <option value="on">On</option>
        <option value="off">Off</option>
      </select>
    </label>
  );
}

/**
 * Edits one layer of production preferences. Empty fields inherit from the layer above
 * (channel → category → content profile → topic → story), shown via `inherited`/`sources`.
 */
export function ContentConfigForm({
  value,
  onChange,
  options,
  inherited,
  sources,
  compact = false,
}: {
  value: ContentConfig;
  onChange: (next: ContentConfig) => void;
  options: ContentOptions | null;
  inherited?: ContentConfig;
  sources?: Record<string, ConfigSource>;
  compact?: boolean;
}) {
  const [more, setMore] = useState(!compact);
  if (!options) return <p className="text-sm text-muted">Loading options…</p>;
  const set = <K extends keyof ContentConfig>(key: K, next: ContentConfig[K]) => {
    const copy = { ...value };
    if (next === null || next === undefined || (typeof next === "string" && next.trim() === "")) delete copy[key];
    else copy[key] = next;
    onChange(copy);
  };
  const src = (key: string) => sources?.[key];
  const inh = inherited || {};
  const longForm = (value.format || inh.format) === "long";

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <SelectField label="Production style" value={value.production_style} options={options.production_styles}
          onChange={(v) => set("production_style", v)} inherited={inh.production_style} source={src("production_style")} />
        <SelectField label="Visual style" value={value.visual_style} options={options.visual_styles}
          onChange={(v) => set("visual_style", v)} inherited={inh.visual_style} source={src("visual_style")} />
        <SelectField label="Format" value={value.format} options={options.formats}
          onChange={(v) => set("format", v as ContentConfig["format"])} inherited={inh.format} source={src("format")} />
      </div>
      {longForm ? (
        <p className="rounded-xl border border-warn/30 bg-[#fff6e8] px-3 py-2 text-xs text-warn">
          Long-form is saved as a preference, but the renderer only produces Shorts (20–60s) today. Scripts for long-form stories are refused until it does.
        </p>
      ) : null}
      <MultiChips label="Storytelling styles" values={value.storytelling_styles} options={options.storytelling_styles}
        onChange={(v) => set("storytelling_styles", v)} inherited={inh.storytelling_styles} source={src("storytelling_styles")} />
      <MultiChips label="Character types" values={value.character_types} options={options.character_types}
        onChange={(v) => set("character_types", v)} inherited={inh.character_types} source={src("character_types")} />

      <button type="button" className="text-xs text-muted underline" onClick={() => setMore((v) => !v)}>
        {more ? "Hide audio, duration & audience" : "Audio, duration & audience…"}
      </button>
      {more ? (
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <label className="block text-xs uppercase tracking-wide text-muted">
              Min duration (s){value.duration_min_s ? null : <Inherited source={src("duration_min_s")} />}
              <input type="number" min={5} max={1800} className="field mt-1 text-sm" placeholder={inh.duration_min_s ? String(inh.duration_min_s) : "30"}
                value={value.duration_min_s ?? ""} onChange={(e) => set("duration_min_s", e.target.value ? Number(e.target.value) : null)} />
            </label>
            <label className="block text-xs uppercase tracking-wide text-muted">
              Max duration (s){value.duration_max_s ? null : <Inherited source={src("duration_max_s")} />}
              <input type="number" min={10} max={3600} className="field mt-1 text-sm" placeholder={inh.duration_max_s ? String(inh.duration_max_s) : "50"}
                value={value.duration_max_s ?? ""} onChange={(e) => set("duration_max_s", e.target.value ? Number(e.target.value) : null)} />
            </label>
            <SelectField label="Aspect ratio" value={value.aspect_ratio} options={options.aspect_ratios}
              onChange={(v) => set("aspect_ratio", v as ContentConfig["aspect_ratio"])} inherited={inh.aspect_ratio} source={src("aspect_ratio")} />
            <SelectField label="Language" value={value.language} options={options.languages}
              onChange={(v) => set("language", v as ContentConfig["language"])} inherited={inh.language} source={src("language")} />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <TriState label="Narration" value={value.narration} onChange={(v) => set("narration", v)} inherited={inh.narration} source={src("narration")} />
            <TriState label="Sound effects" value={value.sound_effects} onChange={(v) => set("sound_effects", v)} inherited={inh.sound_effects} source={src("sound_effects")} />
            <TriState label="Subtitles" value={value.subtitles} onChange={(v) => set("subtitles", v)} inherited={inh.subtitles} source={src("subtitles")} />
            <SelectField label="Music" value={value.music} options={options.music_moods}
              onChange={(v) => set("music", v)} inherited={inh.music} source={src("music")} />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="block text-xs uppercase tracking-wide text-muted">
              Narration style
              <input className="field mt-1 text-sm normal-case" placeholder={inh.narration_style || "e.g. warm storyteller, playful"}
                value={value.narration_style || ""} onChange={(e) => set("narration_style", e.target.value)} />
            </label>
            <label className="block text-xs uppercase tracking-wide text-muted">
              Voice style
              <input className="field mt-1 text-sm normal-case" placeholder={inh.voice_style || "e.g. energetic young voice"}
                value={value.voice_style || ""} onChange={(e) => set("voice_style", e.target.value)} />
            </label>
            <label className="block text-xs uppercase tracking-wide text-muted">
              Target audience
              <input className="field mt-1 text-sm normal-case" placeholder={inh.target_audience || "e.g. kids 8–12, gamers"}
                value={value.target_audience || ""} onChange={(e) => set("target_audience", e.target.value)} />
            </label>
            <label className="block text-xs uppercase tracking-wide text-muted">
              Custom characters
              <input className="field mt-1 text-sm normal-case" placeholder={inh.custom_characters || "e.g. a grumpy tow truck named Rusty"}
                value={value.custom_characters || ""} onChange={(e) => set("custom_characters", e.target.value)} />
            </label>
          </div>
          <label className="block text-xs uppercase tracking-wide text-muted">
            Objectives
            <textarea className="field mt-1 min-h-[64px] text-sm normal-case" placeholder={inh.objectives || "What should viewers feel or learn?"}
              value={value.objectives || ""} onChange={(e) => set("objectives", e.target.value)} />
          </label>
        </div>
      ) : null}
    </div>
  );
}

export function ConfigSummary({ config, options }: { config: ContentConfig; options: ContentOptions | null }) {
  const parts = [
    optionLabel(options?.production_styles, config.production_style),
    optionLabel(options?.visual_styles, config.visual_style),
    (config.storytelling_styles || []).map((id) => optionLabel(options?.storytelling_styles, id)).join(", "),
    config.duration_min_s || config.duration_max_s ? `${config.duration_min_s ?? "?"}–${config.duration_max_s ?? "?"}s` : "",
    config.format === "long" ? "Long-form" : "",
  ].filter(Boolean);
  return <span>{parts.length ? parts.join(" · ") : "Inherits all preferences"}</span>;
}

/* ------------------------------------------------------------------ stories */

export const STAGE_LABELS: Record<StoryStage, string> = {
  not_scripted: "Not scripted",
  scripting: "Scripting…",
  script_draft: "Script draft",
  script_approved: "Script approved",
  script_rejected: "Script rejected",
  script_failed: "Script failed",
  rendering: "Rendering",
  qc_failed: "QC failed",
  ready: "Ready to publish",
  published: "Published",
};

export function storyStatusTone(status: Story["status"]): "good" | "warn" | "bad" | "accent" | "neutral" {
  if (status === "approved") return "good";
  if (status === "rejected") return "bad";
  if (status === "archived") return "neutral";
  return "warn";
}

export function stageTone(stage: StoryStage): "good" | "warn" | "bad" | "accent" | "neutral" {
  if (stage === "published" || stage === "ready") return "good";
  if (stage === "qc_failed" || stage === "script_rejected" || stage === "script_failed") return "bad";
  if (stage === "scripting" || stage === "rendering") return "accent";
  return "neutral";
}

export function flagLabel(flag: string) {
  if (flag.startsWith("copyright:")) return `Possible copyrighted name: ${flag.slice("copyright:".length)}`;
  if (flag === "kids:reviewer") return "The reviewer found it unsuitable for kids";
  if (flag === "review:drawable") return "Needs things the animation can't draw";
  if (flag === "review:on_cast") return "Doesn't use the show's characters";
  if (flag === "review:original") return "Reviewer: too close to a known story";
  if (flag === "review:on_brief") return "Drifted away from what the idea asked for";
  if (flag.startsWith("language:")) return `Words in the wrong script (fixed when the script is written): ${flag.slice("language:".length)}`;
  if (flag.startsWith("off_cast:")) return `Extra characters outside the cast: ${flag.slice("off_cast:".length)}`;
  if (flag.startsWith("kids:")) return `Not suitable for a kids channel: ${flag.slice("kids:".length)}`;
  if (flag.startsWith("incomplete:")) return `Missing ${flag.slice("incomplete:".length).replace(/_/g, " ")}`;
  if (flag === "low_originality") return "Close to an existing story";
  if (flag === "needs_fact_check") return "Needs a fact check";
  return flag.replace(/_/g, " ");
}

/** Predicted scores are model estimates; this badge keeps them visually distinct from measured results. */
export function PredictionBadge({ value }: { value: number }) {
  return (
    <span
      title="AI prediction, not a measured result"
      className="inline-flex items-center gap-1 rounded-full border border-dashed border-ink/30 px-2 py-0.5 text-xs text-ink/80"
    >
      Predicted {Math.round(value)}
    </span>
  );
}

export function ActualBadge({ views, videos }: { views: number | null | undefined; videos: number }) {
  return (
    <span title="Measured from YouTube analytics" className="inline-flex items-center gap-1 rounded-full border border-good/40 bg-[#eef8f2] px-2 py-0.5 text-xs text-good">
      Actual {views != null ? Math.round(views).toLocaleString() : "–"} avg views · {videos} video{videos === 1 ? "" : "s"}
    </span>
  );
}

export function StoryStatusBadges({ story }: { story: Story }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      <StatusBadge tone={storyStatusTone(story.status)}>{story.status}</StatusBadge>
      <StatusBadge tone={stageTone(story.production.stage)}>{STAGE_LABELS[story.production.stage] || story.production.stage}</StatusBadge>
      {story.source !== "ai" ? <StatusBadge>{story.source}</StatusBadge> : null}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: Array<[T, string]>; value: T; onChange: (tab: T) => void }) {
  return (
    <div className="mb-4 flex flex-wrap gap-1 rounded-2xl border border-line bg-card/70 p-1">
      {tabs.map(([id, label]) => (
        <button
          key={id}
          type="button"
          onClick={() => onChange(id)}
          className={`rounded-xl px-3.5 py-1.5 text-sm transition ${value === id ? "bg-ink text-paper" : "text-muted hover:bg-black/5"}`}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ progress */

export const DRAFT_PHASES: Array<[string, string]> = [
  ["queued", "Queued"],
  ["preparing", "Preparing the brief"],
  ["writing", "Writing the words"],
  ["directing", "Planning the scenes"],
  ["checking", "Checking the script"],
  ["saving", "Saving & planning scenes"],
];

const PHASE_LABELS: Record<string, string> = {
  queued: "Waiting to start",
  preparing: "Preparing the story brief",
  writing: "Writing the words",
  directing: "Planning scenes from the words",
  revising: "Fixing issues and rewriting",
  checking: "Checking the script",
  using_template: "Using the built-in template",
  saving: "Saving & planning scenes",
  ready: "Script ready",
  failed: "Failed",
};

export function phaseLabel(phase: string | null | undefined) {
  return PHASE_LABELS[phase || ""] || (phase || "").replace(/_/g, " ");
}

function parseTime(value: string | null | undefined) {
  const parsed = value ? Date.parse(value) : NaN;
  return Number.isNaN(parsed) ? Date.now() : parsed;
}

/** Seconds since `since`, ticking once a second while `active`. */
export function useElapsed(since: string | null | undefined, active: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active]);
  return Math.max(0, Math.round((now - parseTime(since)) / 1000));
}

export function formatSeconds(seconds: number) {
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
}

function Spinner() {
  return <span className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-accent/30 border-t-accent" aria-hidden />;
}

/** One-line script-draft status for lists: live phase while running, the reason when it failed. */
export function DraftStatusLine({ draft, onRetry }: { draft: StoryDraftAttempt | null | undefined; onRetry?: () => void }) {
  const active = Boolean(draft && (draft.status === "queued" || draft.status === "running"));
  const elapsed = useElapsed(draft?.created_at, active);
  if (!draft) return null;
  if (active) {
    return (
      <p className="mt-1.5 flex items-center gap-2 text-xs text-accent">
        <Spinner /> {phaseLabel(draft.status === "queued" ? "queued" : draft.phase)}… {formatSeconds(elapsed)}
      </p>
    );
  }
  if (draft.status === "failed") {
    return (
      <div className="mt-1.5 rounded-xl border border-bad/25 bg-[#fff1f2] px-3 py-2 text-xs text-bad">
        <span className="font-medium">Script draft failed:</span> {draft.error || "Unknown error"}
        {onRetry ? (
          <button type="button" className="ml-2 font-semibold underline" onClick={onRetry}>Retry</button>
        ) : null}
      </div>
    );
  }
  return null;
}

const PIPELINE: Array<{ key: string; label: string }> = [
  { key: "story", label: "Story" },
  { key: "approved", label: "Approved" },
  { key: "script", label: "Script" },
  { key: "script_approved", label: "Script approved" },
  { key: "render", label: "Rendered" },
  { key: "published", label: "Published" },
];

function pipelineIndex(story: Story): number {
  const stage = story.production.stage;
  if (stage === "published") return 5;
  if (stage === "ready") return 4;
  if (stage === "rendering" || stage === "qc_failed" || stage === "script_approved") return 3;
  if (stage === "script_draft") return 2;
  if (story.status === "approved") return 1;
  return 0;
}

/** Where a story is in production, with the live script-draft phase and any failure reason. */
export function ProductionProgress({
  story,
  onDraft,
  busy,
}: {
  story: Story;
  onDraft?: () => void;
  busy?: boolean;
}) {
  const done = pipelineIndex(story);
  const stage = story.production.stage;
  const draft = story.production.draft;
  const drafting = stage === "scripting";
  const elapsed = useElapsed(draft?.created_at, drafting);
  const failed = stage === "script_failed";
  const current = drafting || failed ? 2 : stage === "rendering" ? 4 : Math.min(done + 1, PIPELINE.length - 1);
  const phaseIndex = drafting ? Math.max(0, DRAFT_PHASES.findIndex(([key]) => key === (draft?.status === "queued" ? "queued" : draft?.phase === "revising" ? "writing" : draft?.phase))) : -1;

  return (
    <section className="desk-card mb-4 p-4">
      <ol className="flex flex-wrap items-center gap-x-1 gap-y-2 text-xs">
        {PIPELINE.map((step, i) => {
          const isDone = i <= done && !(i === 2 && failed);
          const isCurrent = i === current && !isDone;
          const isFailed = failed && i === 2;
          return (
            <li key={step.key} className="flex items-center gap-1">
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 ${
                  isFailed
                    ? "border-bad/40 bg-[#fff1f2] text-bad"
                    : isDone
                      ? "border-good/30 bg-[#eef8f2] text-good"
                      : isCurrent
                        ? "border-accent bg-accent/10 font-medium text-ink"
                        : "border-line text-muted"
                }`}
              >
                {isFailed ? "✕" : isDone ? "✓" : isCurrent && (drafting || stage === "rendering") && i === current ? <Spinner /> : i + 1}
                {step.label}
              </span>
              {i < PIPELINE.length - 1 ? <span className="text-muted">›</span> : null}
            </li>
          );
        })}
      </ol>

      {drafting ? (
        <div className="mt-3">
          <div className="flex items-center justify-between text-sm">
            <span className="flex items-center gap-2 font-medium"><Spinner /> {phaseLabel(draft?.status === "queued" ? "queued" : draft?.phase)}…</span>
            <span className="text-xs text-muted">{formatSeconds(elapsed)} · usually 20–60s</span>
          </div>
          <div className="mt-2 grid grid-cols-5 gap-1">
            {DRAFT_PHASES.map(([key, label], i) => (
              <div key={key} title={label}>
                <div className={`h-1.5 rounded-full ${i < phaseIndex ? "bg-good/70" : i === phaseIndex ? "animate-pulse bg-accent" : "bg-black/10"}`} />
                <p className={`mt-1 hidden text-[10px] sm:block ${i === phaseIndex ? "text-ink" : "text-muted"}`}>{label}</p>
              </div>
            ))}
          </div>
          <p className="mt-2 text-xs text-muted">You can leave this page; the draft keeps going and this updates live.</p>
        </div>
      ) : null}

      {failed && draft ? (
        <div className="mt-3 rounded-xl border border-bad/25 bg-[#fff1f2] px-3 py-2 text-sm text-bad">
          <p className="font-medium">The last script draft failed</p>
          <p className="text-xs">{draft.error || "Unknown error"}</p>
          {onDraft ? (
            <button type="button" disabled={busy} className="mt-1 text-xs font-semibold underline disabled:opacity-50" onClick={onDraft}>
              Retry script draft
            </button>
          ) : null}
        </div>
      ) : null}

      {!drafting && !failed && story.status === "approved" && stage === "not_scripted" && onDraft ? (
        <p className="mt-3 text-sm">
          Approved and ready.{" "}
          <button type="button" disabled={busy} className="font-semibold text-accent underline disabled:opacity-50" onClick={onDraft}>
            Draft its script →
          </button>
        </p>
      ) : null}
      {story.status === "draft" ? <p className="mt-3 text-sm text-muted">Review the story below, then approve it to start the script.</p> : null}
    </section>
  );
}

/** Live card for a story-generation batch: what is happening, for how long, and the outcome. */
export function StoryRunProgress({ run, onDismiss, storiesHref }: { run: StoryRun | null; onDismiss?: () => void; storiesHref?: string }) {
  const active = Boolean(run && (run.status === "queued" || run.status === "running"));
  const elapsed = useElapsed(run?.created_at, active);
  if (!run) return null;
  if (active) {
    const step = run.status === "queued" ? 0 : elapsed < 6 ? 1 : 2;
    const steps = ["Queued", `Writing ${run.requested} stor${run.requested === 1 ? "y" : "ies"}`, "Checking originality & saving"];
    return (
      <div className="rounded-2xl border border-accent/30 bg-accent/5 p-3 text-sm">
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-2 font-medium"><Spinner /> {steps[step]}…</span>
          <span className="text-xs text-muted">{formatSeconds(elapsed)}</span>
        </div>
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-black/10">
          <div className="h-full animate-pulse rounded-full bg-accent transition-all duration-1000"
            style={{ width: `${Math.min(92, 12 + elapsed * (60 / Math.max(10, run.requested * 8)))}%` }} />
        </div>
        <p className="mt-1.5 text-xs text-muted">Each new story is compared with every story under this idea; near-duplicates are dropped.</p>
      </div>
    );
  }
  const ok = run.status === "completed";
  const partial = run.status === "partial";
  return (
    <div className={`flex flex-wrap items-start justify-between gap-2 rounded-2xl border p-3 text-sm ${
      ok ? "border-good/30 bg-[#eef8f2] text-good" : partial ? "border-warn/30 bg-[#fff6e8] text-warn" : "border-bad/30 bg-[#fff1f2] text-bad"
    }`}>
      <div>
        <p className="font-medium">
          {ok || partial
            ? `${run.created_count} of ${run.requested} new stor${run.requested === 1 ? "y" : "ies"} written`
            : "Story generation failed"}
          {run.skipped_duplicates ? ` · ${run.skipped_duplicates} near-duplicate${run.skipped_duplicates === 1 ? "" : "s"} skipped` : ""}
        </p>
        {run.error ? <p className="text-xs">{run.error}</p> : null}
        {(ok || partial) && storiesHref ? <a className="text-xs font-semibold underline" href={storiesHref}>Review them →</a> : null}
      </div>
      {onDismiss ? <button type="button" className="text-xs underline" onClick={onDismiss}>Dismiss</button> : null}
    </div>
  );
}
