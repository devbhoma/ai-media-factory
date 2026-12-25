"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Banner, GhostButton, PrimaryButton, StatusBadge } from "@/components/Shell";
import { AuthedImage } from "@/components/media";
import { SeriesVideos } from "@/components/SeriesVideos";
import { defaultLabel, TemplateSelect } from "@/components/templates";
import { api, ContentTemplate, Episode } from "@/lib/api";

export type Look = {
  costume?: string;
  skin_color?: string;
  outfit_color?: string;
  accent?: string;
  hair_style?: string;
  hair_color?: string;
  accessory?: string;
};
export type CastMember = {
  id: string;
  name: string;
  kind: string;
  rig_type: string;
  role: string;
  personality: string;
  description: string;
  appearance_prompt: string;
  voice: { gender?: string; age?: string };
  look: Look;
  reference_image: string | null;
  sprites?: SpriteSet;
  updated_at?: string;
};
export type SpriteSet = {
  status: "none" | "making" | "ready" | "failed";
  done: number;
  total: number;
  error: string;
  variants: { name: string; url: string }[];
};
export type Series = {
  id: string;
  name: string;
  pillar: string;
  premise: string;
  lesson_focus: string;
  audience: string;
  language: string;
  content_nature: string;
  status: "active" | "paused";
  seed_keywords: string[];
  cast_ids: string[];
  template_id?: string | null;
  schedule?: { days: number[]; times: string[] } | null;
  image_provider?: string | null;
};
type Idea = Omit<Series, "id" | "status" | "cast_ids" | "language" | "content_nature"> & { cast: Array<Partial<CastMember>> };
type Listing = { series: Series[]; cast: CastMember[]; pillars: string[]; kinds: string[] };
type TopicResult = { created: Array<{ id: string; title: string }>; rejected: Array<{ title: string; reason: string }>; searches: number };

const RIGS = [
  "human", "child", "elder", "doctor", "scientist", "detective", "stylized_hero", "robot", "alien", "bear", "rabbit",
  "bird", "owl", "lion", "tiger", "elephant", "fox", "deer", "frog", "monkey", "cat", "dog",
];
const COSTUMES = ["casual", "doctor_coat", "lab_coat", "detective_coat", "uniform", "cape", "apron", "armor", "scarf_outfit", "none"];
const ACCESSORIES = ["none", "glasses", "backpack", "scarf", "headphones", "hat", "cape", "stethoscope", "tie"];
const label = (value: string) => value.replace(/_/g, " ");

function Swatch({ color }: { color?: string }) {
  return <span className="inline-block h-3 w-3 rounded-full border border-ink/20 align-middle" style={{ background: color || "transparent" }} />;
}

/** Series (recurring shows) and the channel's character bible. Used on the Channel page. */
export function SeriesManager() {
  const [data, setData] = useState<Listing | null>(null);
  const [ideas, setIdeas] = useState<Idea[]>([]);
  const [editing, setEditing] = useState<Partial<Series> | null>(null);
  const [castEdit, setCastEdit] = useState<Partial<CastMember> | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [lastTopics, setLastTopics] = useState<TopicResult | null>(null);
  const [episodes, setEpisodes] = useState<Episode[] | null>(null);

  const load = useCallback(async () => setData(await api<Listing>("/api/series")), []);
  useEffect(() => {
    load().catch((err) => setError(err.message));
    api<Episode[]>("/api/episodes").then(setEpisodes).catch(() => undefined);
  }, [load]);
  // While a sprite set is being painted, refresh every few seconds to show progress.
  const making = (data?.cast || []).some((member) => member.sprites?.status === "making");
  useEffect(() => {
    if (!making) return;
    const timer = setInterval(() => load().catch(() => undefined), 5000);
    return () => clearInterval(timer);
  }, [making, load]);

  async function run<T>(key: string, action: () => Promise<T>, done?: (result: T) => string) {
    setError("");
    setMessage("");
    setBusy(key);
    try {
      const result = await action();
      await load();
      if (done) setMessage(done(result));
      return result;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy("");
    }
  }

  const castById = Object.fromEntries((data?.cast || []).map((member) => [member.id, member]));

  return (
    <div className="space-y-6">
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}

      <section className="desk-card space-y-3 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-display text-2xl">Series</h2>
            <p className="text-sm text-muted">
              Recurring shows with the same characters. New topics are written inside a series, and autopilot uses
              series topics instead of trend research while any series is active.
            </p>
          </div>
          <div className="flex gap-2">
            <GhostButton disabled={!!busy} onClick={() => setEditing({ name: "", pillar: "stories", status: "active", cast_ids: [], seed_keywords: [] })}>
              New series
            </GhostButton>
            <PrimaryButton disabled={!!busy} onClick={() => run("suggest", async () => {
              const result = await api<{ ideas: Idea[] }>("/api/series/suggest", { method: "POST", body: JSON.stringify({ count: 4 }) });
              setIdeas(result.ideas);
              return result;
            }, (result) => (result.ideas.length ? `${result.ideas.length} ideas below. Pick the ones you like.` : "No usable ideas came back. Try again."))}>
              {busy === "suggest" ? "Thinking…" : "Suggest series"}
            </PrimaryButton>
          </div>
        </div>

        {ideas.length ? (
          <div className="grid gap-3 md:grid-cols-2">
            {ideas.map((idea, index) => (
              <article key={index} className="rounded-2xl border border-dashed border-ink/25 p-4">
                <div className="flex items-center gap-2">
                  <StatusBadge>Idea</StatusBadge>
                  <span className="text-xs uppercase tracking-wide text-muted">{label(idea.pillar)}</span>
                </div>
                <h3 className="mt-1 font-semibold">{idea.name}</h3>
                <p className="text-sm">{idea.premise}</p>
                <p className="text-xs text-muted">Each episode: {idea.lesson_focus}</p>
                <p className="mt-2 text-xs text-muted">Cast: {idea.cast.map((c) => `${c.name} (${label(c.rig_type || "")})`).join(", ") || "none"}</p>
                <div className="mt-3 flex gap-2">
                  <PrimaryButton disabled={!!busy} onClick={() => run("create-idea", async () => {
                    await api("/api/series", { method: "POST", body: JSON.stringify(idea) });
                    setIdeas((list) => list.filter((_, i) => i !== index));
                  }, () => `Created “${idea.name}” with its cast.`)}>Create</PrimaryButton>
                  <GhostButton onClick={() => setIdeas((list) => list.filter((_, i) => i !== index))}>Dismiss</GhostButton>
                </div>
              </article>
            ))}
          </div>
        ) : null}

        {data && data.series.length === 0 && !ideas.length ? (
          <p className="text-sm text-muted">No series yet. Press Suggest series for original ideas with a cast, or create one yourself.</p>
        ) : null}

        <div className="space-y-3">
          {data?.series.map((series) => (
            <article key={series.id} className="rounded-2xl border border-line p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="font-semibold">{series.name}</h3>
                    <StatusBadge tone={series.status === "active" ? "good" : "neutral"}>{series.status}</StatusBadge>
                    <span className="text-xs uppercase tracking-wide text-muted">{label(series.pillar)}</span>
                  </div>
                  <p className="text-sm">{series.premise}</p>
                  {series.lesson_focus ? <p className="text-xs text-muted">Each episode: {series.lesson_focus}</p> : null}
                  {describeSchedule(series.schedule) ? <p className="mt-1 text-xs text-muted">Goes live: {describeSchedule(series.schedule)}</p> : null}
                  <p className="mt-1 text-xs text-muted">
                    Cast: {series.cast_ids.map((id) => castById[id]?.name).filter(Boolean).join(", ") || "none yet"}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <PrimaryButton disabled={!!busy} onClick={() => run(`topics-${series.id}`, async () => {
                    const result = await api<TopicResult>(`/api/series/${series.id}/topics`, { method: "POST", body: JSON.stringify({ count: 6 }) });
                    setLastTopics(result);
                    return result;
                  }, (result) => `Added ${result.created.length} topics to “${series.name}”.` + (result.rejected.length ? ` Skipped ${result.rejected.length}.` : ""))}>
                    {busy === `topics-${series.id}` ? "Writing…" : "New topics"}
                  </PrimaryButton>
                  <GhostButton disabled={!!busy} onClick={() => run(`long-${series.id}`, async () => {
                    const ready = await api<{ episodes: { episode_id: string }[]; min_episodes: number }>(`/api/series/${series.id}/compilation`);
                    if (ready.episodes.length < ready.min_episodes) {
                      throw new Error(`A long video needs ${ready.min_episodes} finished Shorts of this series; ${ready.episodes.length} are ready.`);
                    }
                    if (!window.confirm(`Make one 16:9 long video from ${ready.episodes.length} finished Shorts of “${series.name}”?`)) return null;
                    return api<{ episode_id: string }>(`/api/series/${series.id}/compilation`, { method: "POST", body: JSON.stringify({}) });
                  }, (result) => (result ? "Building the long video. It appears in Episodes for approval when ready." : ""))}>
                    {busy === `long-${series.id}` ? "Starting…" : "Long video"}
                  </GhostButton>
                  <GhostButton onClick={() => setEditing(series)}>Edit</GhostButton>
                  <GhostButton disabled={!!busy} onClick={() => run("status", () => api(`/api/series/${series.id}`, {
                    method: "PATCH", body: JSON.stringify({ status: series.status === "active" ? "paused" : "active" }),
                  }))}>{series.status === "active" ? "Pause" : "Resume"}</GhostButton>
                </div>
              </div>
              {episodes ? <SeriesVideos episodes={episodes.filter((row) => row.show?.id === series.id)} /> : null}
            </article>
          ))}
        </div>

        {lastTopics ? (
          <div className="rounded-2xl bg-black/[0.03] p-4 text-sm">
            <p className="font-medium">Latest topics {lastTopics.searches ? "(using real search phrases)" : ""}</p>
            <ul className="mt-1 list-disc pl-5">
              {lastTopics.created.map((topic) => (
                <li key={topic.id}><Link className="underline" href={`/topics/${topic.id}`}>{topic.title}</Link></li>
              ))}
            </ul>
            {lastTopics.rejected.length ? (
              <details className="mt-2 text-xs text-muted">
                <summary>Skipped ideas</summary>
                <ul className="list-disc pl-5">{lastTopics.rejected.map((item, i) => <li key={i}>{item.title}: {item.reason}</li>)}</ul>
              </details>
            ) : null}
          </div>
        ) : null}
      </section>

      {editing ? (
        <SeriesForm
          series={editing}
          cast={data?.cast || []}
          pillars={data?.pillars || []}
          busy={!!busy}
          onCancel={() => setEditing(null)}
          onSave={(values) => run("save-series", async () => {
            if (values.id) await api(`/api/series/${values.id}`, { method: "PATCH", body: JSON.stringify(values) });
            else await api("/api/series", { method: "POST", body: JSON.stringify(values) });
            setEditing(null);
          }, () => "Series saved.")}
          onDelete={editing.id ? () => run("delete-series", async () => {
            await api(`/api/series/${editing.id}`, { method: "DELETE" });
            setEditing(null);
          }, () => "Series deleted. Its topics stay.") : undefined}
        />
      ) : null}

      <section className="desk-card space-y-3 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-display text-2xl">Cast</h2>
            <p className="text-sm text-muted">
              Your recurring characters. Their look and voice are fixed: scripts can&apos;t change them, so they look the same in every video.
            </p>
          </div>
          <GhostButton onClick={() => setCastEdit({ name: "", kind: "animal", rig_type: "monkey", look: {}, voice: {} })}>Add character</GhostButton>
        </div>
        <div className="grid gap-3 md:grid-cols-3">
          {data?.cast.map((member) => (
            <article key={member.id} className="rounded-2xl border border-line p-4 text-sm">
              {member.reference_image ? (
                <AuthedImage path={member.reference_image} alt={`${member.name} reference`} version={member.updated_at}
                  className="mb-2 aspect-[9/16] w-full max-w-[9rem] rounded-xl border border-line object-cover" />
              ) : null}
              <div className="flex items-center justify-between">
                <h3 className="font-semibold">{member.name}</h3>
                <span className="text-xs text-muted">{label(member.rig_type)}</span>
              </div>
              <p className="text-muted">{member.description || member.appearance_prompt}</p>
              <p className="mt-1 flex items-center gap-1.5 text-xs text-muted">
                <Swatch color={member.look.outfit_color} /> outfit <Swatch color={member.look.skin_color} /> skin
                {member.voice?.gender ? ` · ${member.voice.gender} ${member.voice.age || ""} voice` : ""}
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                <GhostButton onClick={() => setCastEdit(member)}>Edit</GhostButton>
                <GhostButton disabled={!!busy} onClick={() => run(`ref-${member.id}`, () => api(`/api/cast/${member.id}/reference`, { method: "POST" }),
                  () => `Drew a reference picture of ${member.name}.`)}>
                  {busy === `ref-${member.id}` ? "Drawing…" : member.reference_image ? "Redraw picture" : "Draw reference picture"}
                </GhostButton>
                {member.reference_image ? (
                  <GhostButton disabled={!!busy || member.sprites?.status === "making"} onClick={() => run(`sprites-${member.id}`,
                    () => api(`/api/cast/${member.id}/sprites`, { method: "POST" }),
                    () => `Painting ${member.name}'s poses. This takes a few minutes; you can leave this page.`)}>
                    {member.sprites?.status === "making" ? `Painting poses ${member.sprites.done}/${member.sprites.total}…`
                      : member.sprites?.status === "ready" ? "Repaint missing poses" : "Make sprite set"}
                  </GhostButton>
                ) : null}
              </div>
              <SpriteStrip member={member} />
            </article>
          ))}
        </div>
        {data && data.cast.length === 0 ? <p className="text-sm text-muted">No characters yet. Series ideas come with a cast.</p> : null}
      </section>

      {castEdit ? (
        <CastForm
          member={castEdit}
          kinds={data?.kinds || []}
          busy={!!busy}
          onCancel={() => setCastEdit(null)}
          onSave={(values) => run("save-cast", async () => {
            if (values.id) await api(`/api/cast/${values.id}`, { method: "PATCH", body: JSON.stringify(values) });
            else await api("/api/cast", { method: "POST", body: JSON.stringify(values) });
            setCastEdit(null);
          }, () => "Character saved.")}
          onDelete={castEdit.id ? () => run("delete-cast", async () => {
            await api(`/api/cast/${castEdit.id}`, { method: "DELETE" });
            setCastEdit(null);
          }, () => "Character removed from the cast.") : undefined}
        />
      ) : null}
    </div>
  );
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export function describeSchedule(schedule?: Series["schedule"]) {
  if (!schedule || !schedule.days?.length) return "";
  const days = schedule.days.length === 7 ? "Every day" : schedule.days.map((d) => WEEKDAYS[d]).join(", ");
  return `${days} at ${(schedule.times || []).join(", ")} IST`;
}

function SeriesForm({ series, cast, pillars, busy, onSave, onCancel, onDelete }: {
  series: Partial<Series>;
  cast: CastMember[];
  pillars: string[];
  busy: boolean;
  onSave: (values: Partial<Series>) => void;
  onCancel: () => void;
  onDelete?: () => void;
}) {
  const [values, setValues] = useState<Partial<Series>>(series);
  const [templates, setTemplates] = useState<ContentTemplate[]>([]);
  const set = (patch: Partial<Series>) => setValues((current) => ({ ...current, ...patch }));
  const castIds = values.cast_ids || [];
  useEffect(() => {
    api<ContentTemplate[]>("/api/templates?kind=template").then(setTemplates).catch(() => {});
  }, []);
  return (
    <form className="desk-card space-y-3 p-5" onSubmit={(event) => { event.preventDefault(); onSave(values); }}>
      <h2 className="font-display text-2xl">{values.id ? "Edit series" : "New series"}</h2>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="text-sm">Name<input className="field mt-1" required value={values.name || ""} onChange={(e) => set({ name: e.target.value })} /></label>
        <label className="text-sm">Kind
          <select className="field mt-1" value={values.pillar || "stories"} onChange={(e) => set({ pillar: e.target.value })}>
            {pillars.map((pillar) => <option key={pillar} value={pillar}>{label(pillar)}</option>)}
          </select>
        </label>
      </div>
      <label className="block text-sm">Video template (every episode of the series looks this way)
        <TemplateSelect value={values.template_id || ""} onChange={(id) => set({ template_id: id || null })}
          templates={templates.filter((row) => row.status === "active" || row.id === values.template_id)} noneLabel={defaultLabel(templates)} />
      </label>
      <label className="block text-sm">Pictures for this show
        <select className="field mt-1" value={values.image_provider || ""} onChange={(e) => set({ image_provider: e.target.value || null })}>
          <option value="">Channel setting</option>
          <option value="local_first">This Mac first (free), Gemini as backup</option>
          <option value="local">This Mac only (free)</option>
          <option value="illustrated">Gemini first (paid)</option>
        </select>
      </label>
      <label className="block text-sm">Premise (the world, and what happens in every episode)
        <textarea className="field mt-1" rows={2} value={values.premise || ""} onChange={(e) => set({ premise: e.target.value })} />
      </label>
      <label className="block text-sm">Each episode teaches or gives
        <input className="field mt-1" value={values.lesson_focus || ""} onChange={(e) => set({ lesson_focus: e.target.value })} />
      </label>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="text-sm">Audience<input className="field mt-1" value={values.audience || ""} onChange={(e) => set({ audience: e.target.value })} /></label>
        <label className="text-sm">Language
          <select className="field mt-1" value={values.language || ""} onChange={(e) => set({ language: e.target.value })}>
            <option value="">Channel default</option><option value="hi">Hindi</option><option value="en">English</option>
          </select>
        </label>
      </div>
      <label className="block text-sm">Search phrases (one per line: what parents or viewers type)
        <textarea className="field mt-1" rows={3} value={(values.seed_keywords || []).join("\n")}
          onChange={(e) => set({ seed_keywords: e.target.value.split("\n").map((v) => v.trim()).filter(Boolean) })} />
      </label>
      <fieldset className="text-sm">
        <legend>When this show goes live (IST). Leave all days off to use the channel slots.</legend>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          {WEEKDAYS.map((name, day) => {
            const days = values.schedule?.days || [];
            const on = days.includes(day);
            return (
              <button key={name} type="button"
                className={`rounded-full border px-3 py-1.5 text-xs ${on ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted"}`}
                onClick={() => {
                  const next = on ? days.filter((d) => d !== day) : [...days, day].sort();
                  set({ schedule: next.length ? { days: next, times: values.schedule?.times?.length ? values.schedule.times : ["13:00"] } : null });
                }}>
                {name}
              </button>
            );
          })}
          {values.schedule ? (
            <input type="time" className="field w-auto" value={values.schedule.times?.[0] || "13:00"}
              onChange={(e) => set({ schedule: { days: values.schedule?.days || [], times: [e.target.value || "13:00"] } })} />
          ) : null}
        </div>
      </fieldset>
      <fieldset className="text-sm">
        <legend>Cast (up to 6)</legend>
        <div className="mt-1 flex flex-wrap gap-2">
          {cast.map((member) => {
            const on = castIds.includes(member.id);
            return (
              <button key={member.id} type="button"
                className={`rounded-full border px-3 py-1.5 text-xs ${on ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted"}`}
                onClick={() => set({ cast_ids: on ? castIds.filter((id) => id !== member.id) : [...castIds, member.id].slice(0, 6) })}>
                {member.name}
              </button>
            );
          })}
          {cast.length === 0 ? <span className="text-xs text-muted">Add characters in Cast below first.</span> : null}
        </div>
      </fieldset>
      <div className="flex flex-wrap gap-2">
        <PrimaryButton type="submit" disabled={busy}>Save</PrimaryButton>
        <GhostButton type="button" onClick={onCancel}>Cancel</GhostButton>
        {onDelete ? <GhostButton type="button" onClick={onDelete}>Delete series</GhostButton> : null}
      </div>
    </form>
  );
}

function CastForm({ member, kinds, busy, onSave, onCancel, onDelete }: {
  member: Partial<CastMember>;
  kinds: string[];
  busy: boolean;
  onSave: (values: Partial<CastMember>) => void;
  onCancel: () => void;
  onDelete?: () => void;
}) {
  const [values, setValues] = useState<Partial<CastMember>>(member);
  const set = (patch: Partial<CastMember>) => setValues((current) => ({ ...current, ...patch }));
  const look = values.look || {};
  const setLook = (patch: Look) => set({ look: { ...look, ...patch } });
  const voice = values.voice || {};
  return (
    <form className="desk-card space-y-3 p-5" onSubmit={(event) => { event.preventDefault(); onSave(values); }}>
      <h2 className="font-display text-2xl">{values.id ? `Edit ${values.name}` : "New character"}</h2>
      <div className="grid gap-3 md:grid-cols-3">
        <label className="text-sm">Name<input className="field mt-1" required value={values.name || ""} onChange={(e) => set({ name: e.target.value })} /></label>
        <label className="text-sm">Kind
          <select className="field mt-1" value={values.kind || "custom"} onChange={(e) => set({ kind: e.target.value })}>
            {kinds.map((kind) => <option key={kind} value={kind}>{label(kind)}</option>)}
          </select>
        </label>
        <label className="text-sm">Body
          <select className="field mt-1" value={values.rig_type || "human"} onChange={(e) => set({ rig_type: e.target.value })}>
            {RIGS.map((rig) => <option key={rig} value={rig}>{label(rig)}</option>)}
          </select>
        </label>
      </div>
      <label className="block text-sm">Looks like<textarea className="field mt-1" rows={2} value={values.description || ""} onChange={(e) => set({ description: e.target.value })} /></label>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="text-sm">Personality<input className="field mt-1" value={values.personality || ""} onChange={(e) => set({ personality: e.target.value })} /></label>
        <label className="text-sm">Role<input className="field mt-1" placeholder="lead, friend, mentor…" value={values.role || ""} onChange={(e) => set({ role: e.target.value })} /></label>
      </div>
      <div className="grid gap-3 sm:grid-cols-4">
        {(["outfit_color", "skin_color", "hair_color", "accent"] as const).map((field) => (
          <label key={field} className="text-sm">{label(field.replace("_color", ""))}
            <input className="field mt-1 h-10 p-1" type="color" value={look[field] || "#888888"} onChange={(e) => setLook({ [field]: e.target.value })} />
          </label>
        ))}
      </div>
      <div className="grid gap-3 sm:grid-cols-4">
        <label className="text-sm">Clothes
          <select className="field mt-1" value={look.costume || "casual"} onChange={(e) => setLook({ costume: e.target.value })}>
            {COSTUMES.map((c) => <option key={c} value={c}>{label(c)}</option>)}
          </select>
        </label>
        <label className="text-sm">Accessory
          <select className="field mt-1" value={look.accessory || "none"} onChange={(e) => setLook({ accessory: e.target.value })}>
            {ACCESSORIES.map((a) => <option key={a} value={a}>{label(a)}</option>)}
          </select>
        </label>
        <label className="text-sm">Voice
          <select className="field mt-1" value={voice.gender || ""} onChange={(e) => set({ voice: { ...voice, gender: e.target.value } })}>
            <option value="">Any</option><option value="female">Female</option><option value="male">Male</option><option value="neutral">Neutral</option>
          </select>
        </label>
        <label className="text-sm">Age
          <select className="field mt-1" value={voice.age || ""} onChange={(e) => set({ voice: { ...voice, age: e.target.value } })}>
            <option value="">Any</option><option value="child">Child</option><option value="young">Young</option><option value="adult">Adult</option><option value="elder">Elder</option>
          </select>
        </label>
      </div>
      <div className="flex flex-wrap gap-2">
        <PrimaryButton type="submit" disabled={busy}>Save</PrimaryButton>
        <GhostButton type="button" onClick={onCancel}>Cancel</GhostButton>
        {onDelete ? <GhostButton type="button" onClick={onDelete}>Remove from cast</GhostButton> : null}
      </div>
    </form>
  );
}


/** The cast member's painted poses: what the animation draws instead of the simple puppet. */
function SpriteStrip({ member }: { member: CastMember }) {
  const sprites = member.sprites;
  if (!sprites || sprites.status === "none") return null;
  return (
    <div className="mt-2">
      {sprites.status === "failed" ? (
        <p className="text-xs text-bad">Poses stopped at {sprites.done}/{sprites.total}: {sprites.error} Press the button to continue.</p>
      ) : sprites.status === "ready" ? (
        <p className="text-xs text-muted">Videos draw {member.name} from these {sprites.done} painted poses.</p>
      ) : null}
      {sprites.variants.length ? (
        <div className="mt-1 flex gap-1 overflow-x-auto pb-1">
          {sprites.variants.map((variant) => (
            <AuthedImage key={variant.name} path={variant.url} alt={`${member.name}: ${variant.name.replace("_", " ")}`}
              version={member.updated_at} className="h-16 w-auto shrink-0 rounded-md border border-line bg-white object-contain" />
          ))}
        </div>
      ) : null}
    </div>
  );
}
