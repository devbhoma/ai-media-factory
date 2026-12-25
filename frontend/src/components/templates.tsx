"use client";

import { AuthedImage } from "@/components/media";
import type { ContentTemplate, TemplateEngine, TemplatePerformance } from "@/lib/api";

/** What each engine makes, in plain words (the gallery's one-line "type" of a template). */
export const ENGINE_LABELS: Record<TemplateEngine, string> = {
  toon_on_plate: "2D toon characters on painted places",
  cinematic: "A new picture every few seconds",
  motion_graphics: "Animated shapes, numbers and icons",
  puppet_2d: "2D puppet animation",
  cartoon_2d: "2D cartoon animation",
  scene_3d: "Simple 3D scenes",
  block_world: "Our own 3D block world",
};

const ENGINE_TINTS: Record<TemplateEngine, string> = {
  toon_on_plate: "from-amber-200 to-rose-200",
  cinematic: "from-sky-200 to-indigo-200",
  motion_graphics: "from-slate-700 to-slate-900",
  puppet_2d: "from-lime-200 to-emerald-200",
  cartoon_2d: "from-pink-200 to-orange-200",
  scene_3d: "from-teal-200 to-cyan-200",
  block_world: "from-green-200 to-sky-200",
};

export const CAPTION_LABELS: Record<string, string> = {
  word_pop: "Word by word, the spoken word pops",
  karaoke: "Word by word, the spoken word changes colour",
  beat_pill: "Short phrases on a dark pill",
  none: "No captions",
};

export function engineLabel(engine: string | null | undefined) {
  return (engine && ENGINE_LABELS[engine as TemplateEngine]) || "Older content profile";
}

export function renderTimeLabel(seconds: number | null | undefined) {
  if (!seconds) return "";
  const minutes = Math.max(1, Math.round(seconds / 60));
  return `~${minutes} min to render a Short`;
}

export function isTemplate(row: ContentTemplate) {
  return row.kind === "template" || Boolean(row.engine && row.spec);
}

/** The template's preview picture (9:16). Older profiles, and templates without one, get a tinted card. */
export function TemplateThumb({ template, className = "" }: { template: ContentTemplate; className?: string }) {
  if (template.preview_url) {
    return (
      <AuthedImage path={template.preview_url} alt={`Preview of ${template.name}`}
        version={`${template.version || 1}:${template.own_preview ? "own" : "parent"}:${template.updated_at || ""}`}
        className={`aspect-[9/16] w-full rounded-lg border border-line object-cover ${className}`} />
    );
  }
  const tint = ENGINE_TINTS[(template.engine || "puppet_2d") as TemplateEngine] || "from-stone-200 to-stone-300";
  return (
    <div className={`grid aspect-[9/16] w-full place-items-center rounded-lg border border-line bg-gradient-to-b ${tint} p-3 text-center text-xs text-ink/70 ${className}`}>
      {engineLabel(template.engine)}
    </div>
  );
}

/** The "inherit" choice, naming the channel default when there is one. */
export function defaultLabel(templates: ContentTemplate[], inherit = "Channel default") {
  const chosen = templates.find((row) => row.is_default);
  return chosen ? `${inherit} (${chosen.name})` : inherit;
}

/**
 * A select for a topic, story or series: templates first, then older profiles.
 * The empty choice means "inherit" (the series' template or the channel default); `noneLabel` says which.
 */
export function TemplateSelect({ value, onChange, templates, noneLabel = "Channel default", className = "field mt-1", disabled = false }: {
  disabled?: boolean;
  value: string;
  onChange: (id: string) => void;
  templates: ContentTemplate[];
  noneLabel?: string;
  className?: string;
}) {
  const full = templates.filter(isTemplate);
  const profiles = templates.filter((row) => !isTemplate(row));
  const name = (row: ContentTemplate) => `${row.name}${row.status === "archived" ? " (archived)" : ""}`;
  return (
    <select className={className} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
      <option value="">{noneLabel}</option>
      {full.length ? (
        <optgroup label="Video templates">
          {full.map((row) => <option key={row.id} value={row.id}>{name(row)}</option>)}
        </optgroup>
      ) : null}
      {profiles.length ? (
        <optgroup label="Older content profiles">
          {profiles.map((row) => <option key={row.id} value={row.id}>{name(row)}</option>)}
        </optgroup>
      ) : null}
    </select>
  );
}

const compact = new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 });

/** "3 videos · 9K avg views", for a template card. */
export function performanceLine(performance?: TemplatePerformance | null) {
  if (!performance?.videos) return "";
  const videos = `${performance.videos} video${performance.videos === 1 ? "" : "s"}`;
  return `${videos} · ${compact.format(performance.avg_views)} avg views`;
}

/** "1.8× the channel average", or null when there is nothing to compare. */
export function versusChannel(performance?: TemplatePerformance | null) {
  if (!performance?.vs_channel) return null;
  const ratio = performance.vs_channel;
  const tone: "good" | "bad" | "neutral" = !performance.trusted ? "neutral" : ratio >= 1.15 ? "good" : ratio <= 0.85 ? "bad" : "neutral";
  return { text: `${ratio.toFixed(1)}× channel avg`, tone };
}
