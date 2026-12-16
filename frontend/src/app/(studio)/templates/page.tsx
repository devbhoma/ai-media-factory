"use client";

import { useCallback, useEffect, useState } from "react";
import { Banner, EmptyState, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { ConfigSummary, ContentConfigForm, useContentOptions } from "@/components/content";
import { api, ContentConfig, ContentTemplate } from "@/lib/api";

import { ChannelTabs } from "@/components/ChannelTabs";
type Editing = { id: string | null; name: string; description: string; config: ContentConfig };

export default function TemplatesPage() {
  const options = useContentOptions();
  const [templates, setTemplates] = useState<ContentTemplate[]>([]);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setTemplates(await api<ContentTemplate[]>("/api/templates?include_archived=true"));
  }, []);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [load]);

  async function save() {
    if (!editing || !editing.name.trim()) return;
    setSaving(true);
    setError("");
    try {
      const body = JSON.stringify({ name: editing.name.trim(), description: editing.description, config: editing.config });
      if (editing.id) await api(`/api/templates/${editing.id}`, { method: "PATCH", body });
      else await api("/api/templates", { method: "POST", body });
      setMessage(`Saved “${editing.name.trim()}”.`);
      setEditing(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the profile");
    } finally {
      setSaving(false);
    }
  }

  async function setStatus(template: ContentTemplate, status: "active" | "archived") {
    setError("");
    try {
      await api(`/api/templates/${template.id}`, { method: "PATCH", body: JSON.stringify({ status }) });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update the profile");
    }
  }

  return (
    <div>
      <ChannelTabs />
      <PageHeader
        kicker="Library"
        title="Content profiles"
        subtitle="Reusable bundles of production preferences. Attach one to any topic; the topic and each story can still override single fields."
        action={<PrimaryButton onClick={() => setEditing({ id: null, name: "", description: "", config: {} })}>+ New profile</PrimaryButton>}
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}

      {editing ? (
        <section className="desk-card mb-5 space-y-4 p-5">
          <h2 className="font-display text-2xl">{editing.id ? "Edit profile" : "New profile"}</h2>
          <div className="grid gap-3 sm:grid-cols-2">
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

      {templates.length === 0 ? (
        <EmptyState title="No profiles yet" description="Create one to reuse a production style across many topics." />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {templates.map((template) => (
            <article key={template.id} className={`desk-card p-4 ${template.status === "archived" ? "opacity-60" : ""}`}>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h2 className="text-lg font-semibold">{template.name}</h2>
                  {template.description ? <p className="text-sm text-muted">{template.description}</p> : null}
                </div>
                <div className="flex shrink-0 gap-1.5">
                  {template.status === "archived" ? <StatusBadge tone="bad">archived</StatusBadge> : null}
                  <StatusBadge>{template.topic_count} topic{template.topic_count === 1 ? "" : "s"}</StatusBadge>
                </div>
              </div>
              <p className="mt-2 text-sm"><ConfigSummary config={template.config} options={options} /></p>
              <div className="mt-3 flex gap-2">
                <GhostButton className="px-3 py-1.5 text-xs" onClick={() => setEditing({
                  id: template.id, name: template.name, description: template.description, config: template.config || {},
                })}>Edit</GhostButton>
                {template.status === "archived" ? (
                  <GhostButton className="px-3 py-1.5 text-xs" onClick={() => setStatus(template, "active")}>Restore</GhostButton>
                ) : (
                  <GhostButton className="px-3 py-1.5 text-xs" onClick={() => setStatus(template, "archived")}>Archive</GhostButton>
                )}
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
