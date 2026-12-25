"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Banner, GhostButton, PrimaryButton, SHOWS_CHANGED } from "@/components/Shell";
import { AuthedImage } from "@/components/media";
import { defaultLabel, TemplateSelect } from "@/components/templates";
import { api, ContentTemplate } from "@/lib/api";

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
  status: "active" | "paused" | "archived";
  seed_keywords: string[];
  cast_ids: string[];
  template_id?: string | null;
  schedule?: { days: number[]; times: string[] } | null;
  image_provider?: string | null;
};
export type ShowIdea = Omit<Series, "id" | "status" | "cast_ids" | "language" | "content_nature"> & { cast: Array<Partial<CastMember>> };
type Listing = { series: Series[]; cast: CastMember[]; pillars: string[]; kinds: string[] };
export type TopicResult = { created: Array<{ id: string; title: string }>; rejected: Array<{ title: string; reason: string }>; searches: number };

const RIGS = [
  "human", "child", "elder", "doctor", "scientist", "detective", "stylized_hero", "robot", "alien", "bear", "rabbit",
  "bird", "owl", "lion", "tiger", "elephant", "fox", "deer", "frog", "monkey", "cat", "dog",
];
const COSTUMES = ["casual", "doctor_coat", "lab_coat", "detective_coat", "uniform", "cape", "apron", "armor", "scarf_outfit", "none"];
const ACCESSORIES = ["none", "glasses", "backpack", "scarf", "headphones", "hat", "cape", "stethoscope", "tie"];
export const label = (value: string) => value.replace(/_/g, " ");

function Swatch({ color }: { color?: string }) {
  return <span className="inline-block h-3 w-3 rounded-full border border-ink/20 align-middle" style={{ background: color || "transparent" }} />;
}

/** The shows and characters, with one place to run an action, show its result and reload. */
export function useStudioShows() {
  const [data, setData] = useState<Listing | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => setData(await api<Listing>("/api/series")), []);
  useEffect(() => {
    load().catch((err) => setError(err.message));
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
      window.dispatchEvent(new Event(SHOWS_CHANGED));
      if (done) setMessage(done(result));
      return result;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy("");
    }
  }
  const notice = (
    <>
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}
    </>
  );
  return { data, busy, run, notice };
}

/** The characters: of the whole channel, or (`show`) the ones in one show. */
export function CastManager({ show, studio }: { show?: Series; studio: ReturnType<typeof useStudioShows> }) {
  const { data, busy, run } = studio;
  const [castEdit, setCastEdit] = useState<Partial<CastMember> | null>(null);
  const all = data?.cast || [];
  const showsOf = (id: string) => (data?.series || []).filter((row) => row.cast_ids.includes(id) && row.status !== "archived");
  // Everyone in a running show first, then the characters of archived shows.
  const shown = show ? all.filter((member) => show.cast_ids.includes(member.id))
    : [...all.filter((member) => showsOf(member.id).length), ...all.filter((member) => !showsOf(member.id).length)];

  return (
    <div className="space-y-4">
      {castEdit ? (
        <CastForm
          key={castEdit.id || "new"}
          member={castEdit}
          kinds={data?.kinds || []}
          busy={!!busy}
          onCancel={() => setCastEdit(null)}
          onSave={(values) => run("save-cast", async () => {
            if (values.id) await api(`/api/cast/${values.id}`, { method: "PATCH", body: JSON.stringify(values) });
            else {
              const made = await api<CastMember>("/api/cast", { method: "POST", body: JSON.stringify(values) });
              // Added from a show's page: the new character joins that show.
              if (show) await api(`/api/series/${show.id}`, { method: "PATCH", body: JSON.stringify({ cast_ids: [...show.cast_ids, made.id] }) });
            }
            setCastEdit(null);
          }, () => "Character saved.")}
          onDelete={castEdit.id ? () => {
            if (!window.confirm(`Remove ${castEdit.name} from the channel? The character leaves every show.`)) return;
            run("delete-cast", async () => {
              await api(`/api/cast/${castEdit.id}`, { method: "DELETE" });
              setCastEdit(null);
            }, () => "Character removed.");
          } : undefined}
        />
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-2xl text-sm text-muted">Look and voice are fixed: scripts can&apos;t change them, so a character is the same in every video.</p>
        {!show || show.cast_ids.length < 12 ? (
          <GhostButton onClick={() => setCastEdit({ name: "", kind: "animal", rig_type: "monkey", look: {}, voice: {} })}>+ Add character</GhostButton>
        ) : null}
      </div>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {shown.map((member) => (
            <article key={member.id} className="rounded-2xl border border-line bg-card p-4 text-sm">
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
              {!show ? (
                <p className="mt-1 flex flex-wrap gap-x-2 text-xs text-muted">
                  In: {showsOf(member.id).length ? showsOf(member.id).map((row) => (
                    <Link key={row.id} className="underline" href={`/shows/${row.id}?tab=characters`}>{row.name}</Link>
                  )) : "no running show"}
                </p>
              ) : null}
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
      {data && shown.length === 0 ? (
        <p className="text-sm text-muted">{show ? "No characters in this show yet. Add one here, or pick existing ones under Show settings." : "No characters yet."}</p>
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

export function SeriesForm({ series, cast, pillars, busy, onSave, onCancel, onDelete }: {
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
      <h2 className="font-display text-2xl">{values.id ? "Show settings" : "New show"}</h2>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <label className="text-sm">Name<input className="field mt-1" required value={values.name || ""} onChange={(e) => set({ name: e.target.value })} /></label>
        <label className="text-sm">Kind
          <select className="field mt-1" value={values.pillar || "stories"} onChange={(e) => set({ pillar: e.target.value })}>
            {pillars.map((pillar) => <option key={pillar} value={pillar}>{label(pillar)}</option>)}
          </select>
        </label>
      </div>
      <label className="block text-sm">Video template (every episode of the show looks this way)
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
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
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
        <legend>Characters (up to 6)</legend>
        <div className="mt-1 flex flex-wrap gap-2">
          {cast.map((member) => {
            const on = castIds.includes(member.id);
            return (
              <button key={member.id} type="button"
                className={`rounded-full border px-3 py-1.5 text-xs ${on ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted"}`}
                onClick={() => set({ cast_ids: on ? castIds.filter((id) => id !== member.id) : [...castIds, member.id].slice(0, 12) })}>
                {member.name}
              </button>
            );
          })}
          {cast.length === 0 ? <span className="text-xs text-muted">No characters yet. Add them on the Characters page.</span> : null}
        </div>
      </fieldset>
      <div className="flex flex-wrap gap-2">
        <PrimaryButton type="submit" disabled={busy}>Save</PrimaryButton>
        <GhostButton type="button" onClick={onCancel}>Cancel</GhostButton>
        {onDelete ? <GhostButton type="button" onClick={onDelete}>Delete show</GhostButton> : null}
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
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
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
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <label className="text-sm">Personality<input className="field mt-1" value={values.personality || ""} onChange={(e) => set({ personality: e.target.value })} /></label>
        <label className="text-sm">Role<input className="field mt-1" placeholder="lead, friend, mentor…" value={values.role || ""} onChange={(e) => set({ role: e.target.value })} /></label>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
        {(["outfit_color", "skin_color", "hair_color", "accent"] as const).map((field) => (
          <label key={field} className="text-sm">{label(field.replace("_color", ""))}
            <input className="field mt-1 h-10 p-1" type="color" value={look[field] || "#888888"} onChange={(e) => setLook({ [field]: e.target.value })} />
          </label>
        ))}
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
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
        {onDelete ? <GhostButton type="button" onClick={onDelete}>Remove character</GhostButton> : null}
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
