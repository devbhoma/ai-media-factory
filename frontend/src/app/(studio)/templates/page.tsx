"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Banner, EmptyState, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { ConfigSummary, ContentConfigForm, Tabs, useContentOptions } from "@/components/content";
import { CAPTION_LABELS, engineLabel, isTemplate, performanceLine, renderTimeLabel, TemplateThumb, versusChannel } from "@/components/templates";
import { api, ContentConfig, ContentTemplate, TemplateSpec } from "@/lib/api";

import { SettingsTabs } from "@/components/ChannelTabs";

type Tab = "templates" | "profiles";
type Filter = "all" | "builtin" | "mine";

export default function TemplatesPage() {
  const [tab, setTab] = useState<Tab>("templates");
  const [rows, setRows] = useState<ContentTemplate[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    setRows(await api<ContentTemplate[]>("/api/templates?include_archived=true"));
  }, []);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [load]);

  const templates = rows.filter(isTemplate);
  const profiles = rows.filter((row) => !isTemplate(row));

  return (
    <div>
      <SettingsTabs />
      <PageHeader
        kicker="Settings"
        title="Video looks"
        subtitle="A template is the whole look of a video: characters, places, camera, captions, voice and story style. Pick a default for the channel; a show, idea or story can choose another."
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}
      <div className="mb-4">
        <Tabs tabs={[["templates", `Templates (${templates.length})`], ["profiles", `Older profiles (${profiles.length})`]]} value={tab} onChange={setTab} />
      </div>
      {tab === "templates" ? (
        <TemplateGallery templates={templates} reload={load} onError={setError} onMessage={(text) => { setMessage(text); setError(""); }} />
      ) : (
        <ProfilesPanel profiles={profiles} reload={load} onError={setError} onMessage={setMessage} />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- gallery

function TemplateGallery({ templates, reload, onError, onMessage }: {
  templates: ContentTemplate[];
  reload: () => Promise<void>;
  onError: (text: string) => void;
  onMessage: (text: string) => void;
}) {
  const [filter, setFilter] = useState<Filter>("all");
  const [showArchived, setShowArchived] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const defaultTemplate = templates.find((row) => row.is_default);
  const open = templates.find((row) => row.id === openId) || null;

  const shown = useMemo(() => templates.filter((row) => {
    if (!showArchived && row.status === "archived") return false;
    if (filter === "builtin") return row.is_builtin;
    if (filter === "mine") return !row.is_builtin;
    return true;
  }), [templates, filter, showArchived]);

  async function act(run: () => Promise<unknown>, done: string) {
    setBusy(true);
    try {
      await run();
      await reload();
      onMessage(done);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  const makeDefault = (row: ContentTemplate) => act(
    () => api("/api/channel/default-template", { method: "PUT", body: JSON.stringify({ template_id: row.id }) }),
    `New videos now use “${row.name}” unless a show, idea or story picks another.`,
  );
  const copy = (row: ContentTemplate, name: string) => act(async () => {
    const made = await api<ContentTemplate>(`/api/templates/${row.id}/copy`, { method: "POST", body: JSON.stringify({ name: name || null }) });
    setOpenId(made.id);
  }, `Copied “${row.name}”. Change the copy below; the built-in stays as it is.`);
  const setStatus = (row: ContentTemplate, status: "active" | "archived") => act(
    () => api(`/api/templates/${row.id}`, { method: "PATCH", body: JSON.stringify({ status }) }),
    status === "archived" ? `Archived “${row.name}”.` : `Restored “${row.name}”.`,
  );
  const makePreview = (row: ContentTemplate) => act(
    () => api(`/api/templates/${row.id}/preview`, { method: "POST" }),
    `New preview of “${row.name}” ready.`,
  );
  const saveSpec = (row: ContentTemplate, patch: { name: string; description: string; spec: TemplateSpec }) => act(
    () => api(`/api/templates/${row.id}`, { method: "PATCH", body: JSON.stringify(patch) }),
    `Saved “${patch.name}”. Videos already scripted keep the version they started with.`,
  );

  return (
    <div className="space-y-4">
      <section className="desk-card flex flex-wrap items-center justify-between gap-3 p-4 text-sm">
        <p>
          Channel default:{" "}
          {defaultTemplate ? <strong>{defaultTemplate.name}</strong> : <span className="text-muted">none chosen</span>}
          <span className="text-muted"> · used when the show, idea and story don&apos;t pick one.</span>
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {(["all", "builtin", "mine"] as Filter[]).map((key) => (
            <button key={key} type="button" onClick={() => setFilter(key)}
              className={`rounded-full border px-3 py-1 text-xs ${filter === key ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted"}`}>
              {{ all: "All", builtin: "Built-in", mine: "My copies" }[key]}
            </button>
          ))}
          <label className="ml-1 flex items-center gap-1.5 text-xs text-muted">
            <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} /> Show archived
          </label>
        </div>
      </section>

      {open ? (
        <TemplateDetail key={`${open.id}:${open.version}`} template={open} busy={busy} onClose={() => setOpenId(null)}
          onDefault={() => makeDefault(open)} onCopy={(name) => copy(open, name)} onStatus={(status) => setStatus(open, status)}
          onSave={(patch) => saveSpec(open, patch)} onPreview={() => makePreview(open)} />
      ) : null}

      {shown.length === 0 ? (
        <EmptyState title={filter === "mine" ? "No copies yet" : "No templates"}
          description={filter === "mine" ? "Open a built-in template and choose “Make a copy” to change its look." : "Built-in templates appear here once the server has started."} />
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
          {shown.map((row) => (
            <button key={row.id} type="button" onClick={() => setOpenId(row.id === openId ? null : row.id)}
              className={`desk-card group flex flex-col p-2.5 text-left transition hover:-translate-y-0.5 hover:shadow-desk ${row.id === openId ? "ring-2 ring-accent" : ""} ${row.status === "archived" ? "opacity-60" : ""}`}>
              <div className="relative">
                <TemplateThumb template={row} />
                <div className="absolute left-1.5 top-1.5 flex flex-wrap gap-1">
                  {row.is_default ? <StatusBadge tone="good">Default</StatusBadge> : null}
                  {!row.is_builtin ? <StatusBadge tone="accent">My copy</StatusBadge> : null}
                  {row.status === "archived" ? <StatusBadge tone="bad">Archived</StatusBadge> : null}
                </div>
              </div>
              <h3 className="mt-2 text-sm font-semibold leading-snug">{row.name}</h3>
              <p className="mt-0.5 text-xs text-muted">{engineLabel(row.engine)}</p>
              {row.performance?.videos ? (
                <p className="mt-1 flex flex-wrap items-center gap-1 text-[11px]">
                  <span>{performanceLine(row.performance)}</span>
                  {versusChannel(row.performance) ? (
                    <StatusBadge tone={versusChannel(row.performance)!.tone}>{versusChannel(row.performance)!.text}</StatusBadge>
                  ) : null}
                </p>
              ) : null}
              {row.tags?.length ? (
                <p className="mt-1.5 flex flex-wrap gap-1">
                  {row.tags.slice(0, 3).map((tag) => <span key={tag} className="rounded-full bg-black/5 px-2 py-0.5 text-[10px] text-muted">{tag}</span>)}
                </p>
              ) : null}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- detail

function Chips({ items }: { items?: string[] }) {
  if (!items?.length) return <span className="text-muted">—</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {items.map((item) => <span key={item} className="rounded-full border border-line bg-card px-2 py-0.5 text-xs">{item.replace(/_/g, " ")}</span>)}
    </span>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-1 gap-1 border-t border-line py-2 text-sm sm:grid-cols-[150px_1fr]">
      <dt className="text-muted">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function TemplateResults({ template }: { template: ContentTemplate }) {
  const result = template.performance;
  if (!result?.videos) {
    return <p className="mt-2 text-xs text-muted">No published videos with this template yet. Views appear here once YouTube reports them.</p>;
  }
  const versus = versusChannel(result);
  return (
    <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg border border-line bg-black/[0.02] px-3 py-2 text-sm">
      <span><strong>{result.videos}</strong> published</span>
      <span><strong>{Math.round(result.avg_views).toLocaleString("en-IN")}</strong> avg views</span>
      <span><strong>{Math.round(result.views_total).toLocaleString("en-IN")}</strong> views in all</span>
      {result.avg_view_percentage != null ? <span><strong>{Math.round(result.avg_view_percentage)}%</strong> watched on average</span> : null}
      {versus ? <StatusBadge tone={versus.tone}>{versus.text}</StatusBadge> : null}
      {!result.trusted ? <span className="text-xs text-muted">Too few videos to compare fairly yet.</span> : null}
    </div>
  );
}

function TemplateDetail({ template, busy, onClose, onDefault, onCopy, onStatus, onSave, onPreview }: {
  template: ContentTemplate;
  busy: boolean;
  onPreview: () => void;
  onClose: () => void;
  onDefault: () => void;
  onCopy: (name: string) => void;
  onStatus: (status: "active" | "archived") => void;
  onSave: (patch: { name: string; description: string; spec: TemplateSpec }) => void;
}) {
  const spec = template.spec || {};
  const [copyName, setCopyName] = useState("");
  const [copying, setCopying] = useState(false);
  const [editing, setEditing] = useState(false);
  const short = spec.formats?.short;
  const long = spec.formats?.long;
  const seconds = (range?: number[]) => (range?.length === 2 ? `${range[0]}–${range[1]} s` : "");

  return (
    <section className="desk-card p-5">
      <div className="flex flex-col gap-5 md:flex-row">
        <div className="w-full shrink-0 space-y-2 md:w-56">
          <TemplateThumb template={template} />
          {!template.is_builtin ? (
            <>
              {!template.preview_current ? (
                <p className="text-xs text-muted">
                  {template.own_preview ? "This picture shows an older version of the look." : "This picture shows the template it was copied from."}
                </p>
              ) : null}
              <GhostButton className="w-full px-3 py-1.5 text-xs" disabled={busy} onClick={onPreview}>
                {busy ? "Drawing… (about a minute)" : "Make a new preview"}
              </GhostButton>
            </>
          ) : null}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="font-display text-2xl">{template.name}</h2>
              <p className="text-sm text-muted">
                {engineLabel(template.engine)}
                {template.est_render_s ? ` · ${renderTimeLabel(template.est_render_s)}` : ""}
                {` · version ${template.version || 1}`}
                {template.is_builtin ? " · built-in" : " · your copy"}
              </p>
            </div>
            <GhostButton className="px-3 py-1.5 text-xs" onClick={onClose}>Close</GhostButton>
          </div>
          {template.description ? <p className="mt-2 text-sm">{template.description}</p> : null}
          <TemplateResults template={template} />

          <div className="mt-3 flex flex-wrap gap-2">
            {!template.is_default && template.status === "active" ? (
              <PrimaryButton disabled={busy} onClick={onDefault}>Use as channel default</PrimaryButton>
            ) : null}
            {template.is_default ? <StatusBadge tone="good">Channel default</StatusBadge> : null}
            <GhostButton disabled={busy} onClick={() => setCopying((value) => !value)}>Make a copy</GhostButton>
            {!template.is_builtin && !editing ? <GhostButton disabled={busy} onClick={() => setEditing(true)}>Change the look</GhostButton> : null}
            {template.status === "archived" ? (
              <GhostButton disabled={busy} onClick={() => onStatus("active")}>Restore</GhostButton>
            ) : !template.is_default ? (
              <GhostButton disabled={busy} onClick={() => onStatus("archived")}>Archive</GhostButton>
            ) : null}
          </div>
          {copying ? (
            <form className="mt-3 flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); onCopy(copyName.trim()); setCopying(false); }}>
              <label className="text-sm">Name of the copy
                <input className="field mt-1 w-72" maxLength={120} placeholder={`${template.name} (my copy)`} value={copyName}
                  onChange={(e) => setCopyName(e.target.value)} />
              </label>
              <PrimaryButton type="submit" disabled={busy}>Copy</PrimaryButton>
            </form>
          ) : null}
          {template.is_builtin ? (
            <p className="mt-2 text-xs text-muted">Built-in templates stay as they are and get improvements with app updates. To change the look, make a copy.</p>
          ) : null}

          {editing ? (
            <SpecEditor template={template} busy={busy} onCancel={() => setEditing(false)}
              onSave={(patch) => { onSave(patch); setEditing(false); }} />
          ) : (
            <dl className="mt-4">
              <Row label="Art style">{spec.look?.art_style || "—"}</Row>
              <Row label="Colour moods"><Chips items={spec.look?.palettes} /></Row>
              <Row label="Light"><Chips items={spec.look?.lighting} /></Row>
              <Row label="Characters">{spec.characters?.grammar?.description || (spec.characters?.source === "none" ? "No characters" : "Designed for each video")}</Row>
              <Row label="Places">{spec.places?.style || "—"}{spec.places?.cutaway_allowed ? " · cutaway views allowed" : ""}</Row>
              <Row label="Camera">
                {spec.camera?.avg_shot_s ? `A new shot about every ${spec.camera.avg_shot_s} s · ` : ""}
                <Chips items={[...(spec.camera?.moves || []), ...(spec.camera?.transitions || [])]} />
              </Row>
              <Row label="Captions">
                {CAPTION_LABELS[spec.text?.captions || "none"]}
                {spec.text?.callouts?.length ? <span className="text-muted"> · callouts: {spec.text.callouts.map((c) => c.replace(/_/g, " ")).join(", ")}</span> : null}
              </Row>
              <Row label="Voice and music">
                {spec.audio?.narration === false ? "No narration" : `Narrated, ${spec.audio?.emotion || "natural"} delivery`}
                {spec.audio?.music_moods?.length ? <span className="text-muted"> · music: {spec.audio.music_moods.join(", ")}</span> : null}
              </Row>
              <Row label="Story">
                <Chips items={spec.story?.patterns} />
                {spec.story?.guidance ? <p className="mt-1 text-muted">{spec.story.guidance}</p> : null}
              </Row>
              <Row label="Formats">
                {short ? `Short ${short.aspect} ${seconds(short.seconds)}` : ""}
                {short && long ? " · " : ""}
                {long ? `Long ${long.aspect} ${seconds(long.seconds)}` : ""}
              </Row>
            </dl>
          )}
        </div>
      </div>
    </section>
  );
}

const lines = (text: string) => text.split("\n").map((v) => v.trim()).filter(Boolean);

function SpecEditor({ template, busy, onCancel, onSave }: {
  template: ContentTemplate;
  busy: boolean;
  onCancel: () => void;
  onSave: (patch: { name: string; description: string; spec: TemplateSpec }) => void;
}) {
  const spec = template.spec || {};
  const [name, setName] = useState(template.name);
  const [description, setDescription] = useState(template.description);
  const [artStyle, setArtStyle] = useState(spec.look?.art_style || "");
  const [palettes, setPalettes] = useState((spec.look?.palettes || []).join("\n"));
  const [lighting, setLighting] = useState((spec.look?.lighting || []).join("\n"));
  const [placeStyle, setPlaceStyle] = useState(spec.places?.style || "");
  const [captions, setCaptions] = useState(spec.text?.captions || "word_pop");
  const [position, setPosition] = useState(spec.text?.caption_position || "bottom");
  const [music, setMusic] = useState((spec.audio?.music_moods || []).join(", "));
  const [guidance, setGuidance] = useState(spec.story?.guidance || "");

  function save() {
    onSave({
      name: name.trim() || template.name,
      description,
      spec: {
        ...spec,
        look: { ...spec.look, art_style: artStyle.trim(), palettes: lines(palettes), lighting: lines(lighting) },
        places: { ...spec.places, style: placeStyle.trim() },
        text: { ...spec.text, captions, caption_position: position },
        audio: { ...spec.audio, music_moods: music.split(",").map((v) => v.trim()).filter(Boolean) },
        story: { ...spec.story, guidance: guidance.trim() },
      },
    });
  }

  return (
    <form className="mt-4 space-y-3" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="text-sm">Name<input className="field mt-1" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label className="text-sm">When to use it<input className="field mt-1" maxLength={1000} value={description} onChange={(e) => setDescription(e.target.value)} /></label>
      </div>
      <label className="block text-sm">Art style (how every picture should look)
        <textarea className="field mt-1" rows={2} value={artStyle} onChange={(e) => setArtStyle(e.target.value)} />
      </label>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="text-sm">Colour moods (one per line; each video picks one it hasn&apos;t used lately)
          <textarea className="field mt-1" rows={4} value={palettes} onChange={(e) => setPalettes(e.target.value)} />
        </label>
        <label className="text-sm">Light (one per line)
          <textarea className="field mt-1" rows={4} value={lighting} onChange={(e) => setLighting(e.target.value)} />
        </label>
      </div>
      <label className="block text-sm">Places (how backgrounds are painted)
        <textarea className="field mt-1" rows={2} value={placeStyle} onChange={(e) => setPlaceStyle(e.target.value)} />
      </label>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <label className="text-sm">Captions
          <select className="field mt-1" value={captions} onChange={(e) => setCaptions(e.target.value as typeof captions)}>
            {Object.entries(CAPTION_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <label className="text-sm">Caption position
          <select className="field mt-1" value={position} onChange={(e) => setPosition(e.target.value as typeof position)}>
            <option value="bottom">Lower third</option><option value="middle">Middle</option><option value="top">Top</option>
          </select>
        </label>
        <label className="text-sm">Music moods (comma separated)
          <input className="field mt-1" value={music} onChange={(e) => setMusic(e.target.value)} />
        </label>
      </div>
      <label className="block text-sm">Story guidance (what the writer should do)
        <textarea className="field mt-1" rows={3} value={guidance} onChange={(e) => setGuidance(e.target.value)} />
      </label>
      <div className="flex gap-2">
        <PrimaryButton type="submit" disabled={busy || !artStyle.trim()}>Save as a new version</PrimaryButton>
        <GhostButton type="button" onClick={onCancel}>Cancel</GhostButton>
      </div>
    </form>
  );
}

// ---------------------------------------------------------------------------------------------- profiles

type Editing = { id: string | null; name: string; description: string; config: ContentConfig };

function ProfilesPanel({ profiles, reload, onError, onMessage }: {
  profiles: ContentTemplate[];
  reload: () => Promise<void>;
  onError: (text: string) => void;
  onMessage: (text: string) => void;
}) {
  const options = useContentOptions();
  const [editing, setEditing] = useState<Editing | null>(null);
  const [saving, setSaving] = useState(false);

  async function save() {
    if (!editing || !editing.name.trim()) return;
    setSaving(true);
    onError("");
    try {
      const body = JSON.stringify({ name: editing.name.trim(), description: editing.description, config: editing.config });
      if (editing.id) await api(`/api/templates/${editing.id}`, { method: "PATCH", body });
      else await api("/api/templates", { method: "POST", body });
      onMessage(`Saved “${editing.name.trim()}”.`);
      setEditing(null);
      await reload();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Could not save the profile");
    } finally {
      setSaving(false);
    }
  }

  async function setStatus(profile: ContentTemplate, status: "active" | "archived") {
    onError("");
    try {
      await api(`/api/templates/${profile.id}`, { method: "PATCH", body: JSON.stringify({ status }) });
      await reload();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Could not update the profile");
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-2xl text-sm text-muted">
          Profiles are the older way to set production preferences (format, length, voice) without a full look. They still work on ideas;
          templates are the better choice for new work.
        </p>
        <PrimaryButton onClick={() => setEditing({ id: null, name: "", description: "", config: {} })}>+ New profile</PrimaryButton>
      </div>
      {editing ? (
        <section className="desk-card space-y-4 p-5">
          <h2 className="font-display text-2xl">{editing.id ? "Edit profile" : "New profile"}</h2>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="block text-sm">
              Name
              <input className="field mt-1" maxLength={120} placeholder="e.g. Kids 3D adventure" value={editing.name}
                onChange={(e) => setEditing({ ...editing, name: e.target.value })} />
            </label>
            <label className="block text-sm">
              Description
              <input className="field mt-1" maxLength={1000} placeholder="When to use this profile" value={editing.description}
                onChange={(e) => setEditing({ ...editing, description: e.target.value })} />
            </label>
          </div>
          <ContentConfigForm value={editing.config} onChange={(config) => setEditing({ ...editing, config })} options={options} />
          <div className="flex gap-2">
            <PrimaryButton onClick={save} disabled={saving || !editing.name.trim()}>{saving ? "Saving…" : "Save profile"}</PrimaryButton>
            <GhostButton onClick={() => setEditing(null)}>Cancel</GhostButton>
          </div>
        </section>
      ) : null}
      {profiles.length === 0 ? (
        <EmptyState title="No profiles" description="Nothing to do here: use a video template instead." />
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {profiles.map((profile) => (
            <article key={profile.id} className={`desk-card p-4 ${profile.status === "archived" ? "opacity-60" : ""}`}>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h2 className="text-lg font-semibold">{profile.name}</h2>
                  {profile.description ? <p className="text-sm text-muted">{profile.description}</p> : null}
                </div>
                <div className="flex shrink-0 gap-1.5">
                  {profile.status === "archived" ? <StatusBadge tone="bad">archived</StatusBadge> : null}
                  <StatusBadge>{profile.topic_count} idea{profile.topic_count === 1 ? "" : "s"}</StatusBadge>
                </div>
              </div>
              <p className="mt-2 text-sm"><ConfigSummary config={profile.config} options={options} /></p>
              <div className="mt-3 flex gap-2">
                <GhostButton className="px-3 py-1.5 text-xs" onClick={() => setEditing({
                  id: profile.id, name: profile.name, description: profile.description, config: profile.config || {},
                })}>Edit</GhostButton>
                {profile.status === "archived" ? (
                  <GhostButton className="px-3 py-1.5 text-xs" onClick={() => setStatus(profile, "active")}>Restore</GhostButton>
                ) : (
                  <GhostButton className="px-3 py-1.5 text-xs" onClick={() => setStatus(profile, "archived")}>Archive</GhostButton>
                )}
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
