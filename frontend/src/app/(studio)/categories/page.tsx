"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { ActualBadge, CategoryPicker, ConfigSummary, ContentConfigForm, pathLabel, useCategories, useContentOptions } from "@/components/content";
import { api, Category, ContentConfig } from "@/lib/api";
import { useRealtimeEvent } from "@/lib/realtime";

import { SettingsTabs } from "@/components/ChannelTabs";
const CONTENT_TYPES = ["entertainment", "education", "factual", "fiction", "interactive", "mixed"];

type Suggestion = { name: string; description: string; rationale: string; parent_id?: string; parent_path?: string[] };

export default function CategoriesPage() {
  const [showArchived, setShowArchived] = useState(false);
  const { categories, error: loadError, reload } = useCategories(showArchived);
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [discover, setDiscover] = useState<{ suggestions: Suggestion[]; note?: string } | null>(null);
  const [newRoot, setNewRoot] = useState("");

  useRealtimeEvent("category.changed", () => reload());

  const byParent = useMemo(() => {
    const map = new Map<string | null, Category[]>();
    categories.forEach((row) => {
      const list = map.get(row.parent_id) || [];
      list.push(row);
      map.set(row.parent_id, list);
    });
    map.forEach((list) => list.sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name)));
    return map;
  }, [categories]);

  // Topic counts rolled up from all descendants.
  const subtreeTopics = useMemo(() => {
    const totals = new Map<string, number>();
    const visit = (row: Category): number => {
      const total = row.topic_count + (byParent.get(row.id) || []).reduce((sum, child) => sum + visit(child), 0);
      totals.set(row.id, total);
      return total;
    };
    (byParent.get(null) || []).forEach(visit);
    return totals;
  }, [byParent]);

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return null;
    const keep = new Set<string>();
    const byId = new Map(categories.map((row) => [row.id, row]));
    categories.forEach((row) => {
      if (row.name.toLowerCase().includes(needle) || row.description.toLowerCase().includes(needle)) {
        let current: Category | undefined = row;
        while (current) {
          keep.add(current.id);
          current = current.parent_id ? byId.get(current.parent_id) : undefined;
        }
      }
    });
    return keep;
  }, [categories, query]);

  const selected = categories.find((row) => row.id === selectedId) || null;

  function toggle(id: string) {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function addRoot(event: React.FormEvent) {
    event.preventDefault();
    if (!newRoot.trim()) return;
    setError("");
    try {
      const row = await api<Category>("/api/categories", { method: "POST", body: JSON.stringify({ name: newRoot.trim() }) });
      setNewRoot("");
      setSelectedId(row.id);
      reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add the category");
    }
  }

  async function runDiscover() {
    setError("");
    setDiscover({ suggestions: [], note: "Looking for gaps in your tree…" });
    try {
      setDiscover(await api<{ suggestions: Suggestion[]; note?: string }>("/api/categories/discover", { method: "POST" }));
    } catch (err) {
      setDiscover(null);
      setError(err instanceof Error ? err.message : "Discovery failed");
    }
  }

  async function addSuggestion(item: Suggestion) {
    if (!item.parent_id) return;
    try {
      await api(`/api/categories/${item.parent_id}/children`, { method: "POST", body: JSON.stringify({ names: [item.name] }) });
      setDiscover((current) => (current ? { ...current, suggestions: current.suggestions.filter((s) => s !== item) } : current));
      setMessage(`Added “${item.name}”.`);
      reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add the category");
    }
  }

  const renderNode = (row: Category) => {
    if (visible && !visible.has(row.id)) return null;
    const children = byParent.get(row.id) || [];
    const isOpen = expanded.has(row.id) || Boolean(visible);
    const archived = row.status === "archived";
    return (
      <li key={row.id}>
        <div
          className={`group flex items-center gap-1.5 rounded-lg px-1.5 py-1 text-sm ${selectedId === row.id ? "bg-accent/10" : "hover:bg-black/5"}`}
        >
          <button
            type="button"
            className={`h-5 w-5 shrink-0 rounded text-xs text-muted ${children.length ? "hover:bg-black/10" : "invisible"}`}
            onClick={() => toggle(row.id)}
            aria-label={isOpen ? "Collapse" : "Expand"}
          >
            {isOpen ? "▾" : "▸"}
          </button>
          <button type="button" className="min-w-0 flex-1 truncate text-left" onClick={() => setSelectedId(row.id)}>
            <span className={`${row.depth === 0 ? "font-semibold" : ""} ${archived ? "text-muted line-through" : ""}`}>{row.name}</span>
            {children.length ? <span className="ml-1 text-[11px] text-muted">{children.length}</span> : null}
          </button>
          {row.automation_enabled === false ? <span title="Automation off" className="text-[10px] text-muted">⏸</span> : null}
          {subtreeTopics.get(row.id) ? (
            <span className="rounded-full bg-black/5 px-1.5 text-[11px] text-muted" title="Ideas in this category and below">
              {subtreeTopics.get(row.id)}
            </span>
          ) : null}
          {row.performance ? (
            <span className="rounded-full bg-[#eef8f2] px-1.5 text-[11px] text-good" title="Actual average views">
              {Math.round(row.performance.avg_views || 0).toLocaleString()}
            </span>
          ) : null}
        </div>
        {isOpen && children.length ? <ul className="ml-4 border-l border-line pl-1.5">{children.map(renderNode)}</ul> : null}
      </li>
    );
  };

  return (
    <div>
      <SettingsTabs />
      <PageHeader
        kicker="Settings"
        title="Categories"
        subtitle={`${categories.length} categories. Ideas inherit each level's production preferences. Archiving hides a branch without deleting anything.`}
        action={<GhostButton onClick={runDiscover}>Discover new categories</GhostButton>}
      />
      {loadError || error ? <Banner tone="bad">{loadError || error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}

      {discover ? (
        <section className="desk-card mb-4 p-4">
          <div className="flex items-center justify-between">
            <h2 className="font-display text-xl">Suggested categories</h2>
            <button type="button" className="text-sm text-muted underline" onClick={() => setDiscover(null)}>Close</button>
          </div>
          {discover.note ? <p className="text-sm text-muted">{discover.note}</p> : null}
          <ul className="mt-2 space-y-2">
            {discover.suggestions.map((item) => (
              <li key={`${item.parent_id}-${item.name}`} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-black/[0.03] px-3 py-2 text-sm">
                <div>
                  <p><span className="text-muted">{pathLabel(item.parent_path)} › </span><span className="font-medium">{item.name}</span></p>
                  {item.rationale ? <p className="text-xs text-muted">{item.rationale}</p> : null}
                </div>
                <PrimaryButton className="px-3 py-1.5 text-xs" onClick={() => addSuggestion(item)}>Add</PrimaryButton>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(300px,420px)_1fr]">
        <section className="desk-card p-3">
          <input className="field mb-2 text-sm" placeholder="Search categories…" value={query} onChange={(e) => setQuery(e.target.value)} />
          <div className="mb-2 flex items-center justify-between px-1 text-xs text-muted">
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} /> Show archived
            </label>
            <button type="button" className="underline" onClick={() => setExpanded(new Set())}>Collapse all</button>
          </div>
          <ul className="max-h-[65vh] overflow-y-auto pr-1">{(byParent.get(null) || []).map(renderNode)}</ul>
          <form onSubmit={addRoot} className="mt-3 flex gap-2 border-t border-line pt-3">
            <input className="field py-2 text-sm" placeholder="New top-level category" value={newRoot} onChange={(e) => setNewRoot(e.target.value)} />
            <GhostButton type="submit" className="shrink-0">Add</GhostButton>
          </form>
        </section>

        {selected ? (
          <CategoryPanel
            key={selected.id + selected.status}
            category={selected}
            categories={categories}
            topicTotal={subtreeTopics.get(selected.id) || 0}
            onChanged={(text, id) => {
              if (text) setMessage(text);
              if (id) {
                setSelectedId(id);
                setExpanded((current) => new Set(current).add(selected.id));
              }
              reload();
            }}
            onError={setError}
          />
        ) : (
          <section className="desk-card p-6 text-sm text-muted">
            Select a category to rename it, move it, set its production preferences, toggle automation, or get AI suggestions for subcategories.
          </section>
        )}
      </div>
    </div>
  );
}

function CategoryPanel({
  category,
  categories,
  topicTotal,
  onChanged,
  onError,
}: {
  category: Category;
  categories: Category[];
  topicTotal: number;
  onChanged: (message?: string, selectId?: string) => void;
  onError: (message: string) => void;
}) {
  const options = useContentOptions();
  const [name, setName] = useState(category.name);
  const [description, setDescription] = useState(category.description);
  const [contentType, setContentType] = useState(category.content_type);
  const [evergreen, setEvergreen] = useState(category.is_evergreen);
  const [automation, setAutomation] = useState(category.automation_enabled);
  const [preferences, setPreferences] = useState<ContentConfig>(category.preferences || {});
  const [parentId, setParentId] = useState<string | null>(category.parent_id);
  const [child, setChild] = useState("");
  const [suggestions, setSuggestions] = useState<{ source: string; suggestions: Suggestion[] } | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);

  // A category cannot move under itself or its own descendants.
  const moveTargets = useMemo(() => {
    const blocked = new Set<string>([category.id]);
    let grew = true;
    while (grew) {
      grew = false;
      categories.forEach((row) => {
        if (row.parent_id && blocked.has(row.parent_id) && !blocked.has(row.id)) {
          blocked.add(row.id);
          grew = true;
        }
      });
    }
    return categories.filter((row) => !blocked.has(row.id));
  }, [categories, category.id]);

  // Preferences inherited from ancestors, nearest last.
  const inherited = useMemo(() => {
    const byId = new Map(categories.map((row) => [row.id, row]));
    const chain: Category[] = [];
    let current = category.parent_id ? byId.get(category.parent_id) : undefined;
    while (current) {
      chain.unshift(current);
      current = current.parent_id ? byId.get(current.parent_id) : undefined;
    }
    return chain.reduce<ContentConfig>((acc, row) => ({ ...acc, ...(row.preferences || {}) }), {});
  }, [categories, category]);

  async function call<T>(task: () => Promise<T>, done?: string, selectId?: string) {
    setSaving(true);
    onError("");
    try {
      const result = await task();
      onChanged(done, selectId);
      return result;
    } catch (err) {
      onError(err instanceof Error ? err.message : "Request failed");
      return null;
    } finally {
      setSaving(false);
    }
  }

  const save = () =>
    call(() =>
      api(`/api/categories/${category.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name,
          description,
          content_type: contentType,
          is_evergreen: evergreen,
          automation_enabled: automation,
          preferences,
          ...(parentId !== category.parent_id ? { parent_id: parentId } : {}),
        }),
      }), "Category saved.");

  async function addChild(event: React.FormEvent) {
    event.preventDefault();
    if (!child.trim()) return;
    const row = await call(
      () => api<Category>("/api/categories", { method: "POST", body: JSON.stringify({ name: child.trim(), parent_id: category.id }) }),
      `Added “${child.trim()}”.`,
    );
    if (row) setChild("");
  }

  async function suggest() {
    setSuggestions({ source: "loading", suggestions: [] });
    try {
      setSuggestions(await api<{ source: string; suggestions: Suggestion[] }>(`/api/categories/${category.id}/suggestions`, { method: "POST" }));
      setPicked([]);
    } catch (err) {
      setSuggestions(null);
      onError(err instanceof Error ? err.message : "Could not get suggestions");
    }
  }

  async function addPicked() {
    if (!picked.length) return;
    const result = await call(
      () => api<{ created: Category[]; errors: Array<{ name: string; error: string }> }>(`/api/categories/${category.id}/children`, {
        method: "POST", body: JSON.stringify({ names: picked }),
      }),
    );
    if (result) {
      onChanged(`Added ${result.created.length} subcategor${result.created.length === 1 ? "y" : "ies"}.` +
        (result.errors.length ? ` Skipped: ${result.errors.map((e) => `${e.name} (${e.error})`).join(", ")}` : ""));
      setSuggestions(null);
    }
  }

  const archived = category.status === "archived";

  return (
    <section className="desk-card space-y-5 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs uppercase tracking-wide text-muted">{pathLabel(category.path.slice(0, -1)) || "Top level"}</p>
          <h2 className="font-display text-3xl">{category.name}</h2>
          <div className="mt-1 flex flex-wrap gap-1.5">
            <StatusBadge tone={archived ? "bad" : "good"}>{category.status}</StatusBadge>
            <StatusBadge>{category.source}</StatusBadge>
            <Link href={`/topics?category=${category.id}`} className="text-xs text-muted underline">{topicTotal} ideas in this branch</Link>
            {category.performance ? <ActualBadge views={category.performance.avg_views} videos={category.performance.videos} /> : null}
          </div>
        </div>
        {archived ? (
          <GhostButton disabled={saving} onClick={() => call(() => api(`/api/categories/${category.id}/restore`, { method: "POST" }), "Restored.")}>Restore</GhostButton>
        ) : (
          <GhostButton disabled={saving} onClick={() => {
            if (window.confirm(`Archive “${category.name}” and everything under it? Ideas keep their data and can be restored.`)) {
              call(() => api(`/api/categories/${category.id}/archive`, { method: "POST" }), "Archived with all subcategories.");
            }
          }}>Archive branch</GhostButton>
        )}
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="block text-sm">
          Name
          <input className="field mt-1" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <div className="text-sm">
          Parent (move)
          <div className="mt-1">
            <CategoryPicker categories={moveTargets} value={parentId} onChange={setParentId} />
          </div>
        </div>
      </div>
      <label className="block text-sm">
        Description
        <textarea className="field mt-1 min-h-[60px]" value={description} onChange={(e) => setDescription(e.target.value)} />
      </label>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <label className="block text-sm">
          Content type
          <select className="field mt-1" value={contentType} onChange={(e) => setContentType(e.target.value)}>
            {CONTENT_TYPES.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 pt-6 text-sm">
          <input type="checkbox" checked={evergreen} onChange={(e) => setEvergreen(e.target.checked)} /> Evergreen content
        </label>
        <label className="flex items-center gap-2 pt-6 text-sm">
          <input type="checkbox" checked={automation} onChange={(e) => setAutomation(e.target.checked)} /> Allow automation
        </label>
      </div>
      {!automation ? <p className="-mt-3 text-xs text-muted">Daily automation skips ideas in this category and everything below it.</p> : null}

      <div>
        <h3 className="font-display text-xl">Production preferences</h3>
        <p className="mb-3 text-xs text-muted">
          Applied to every idea in this branch unless a subcategory, content profile, idea or story overrides it.
          {Object.keys(inherited).length ? <> Inherited: <ConfigSummary config={inherited} options={options} /></> : null}
        </p>
        <ContentConfigForm value={preferences} onChange={setPreferences} options={options} inherited={inherited} compact />
      </div>

      <PrimaryButton disabled={saving} onClick={save}>{saving ? "Saving…" : "Save category"}</PrimaryButton>

      <div className="border-t border-line pt-4">
        <h3 className="font-display text-xl">Subcategories</h3>
        <form onSubmit={addChild} className="mt-2 flex gap-2">
          <input className="field py-2 text-sm" placeholder={`New subcategory under ${category.name}`} value={child} onChange={(e) => setChild(e.target.value)} />
          <GhostButton type="submit" className="shrink-0" disabled={saving || archived}>Add</GhostButton>
          <GhostButton type="button" className="shrink-0" onClick={suggest} disabled={archived}>Suggest with AI</GhostButton>
        </form>
        {suggestions ? (
          <div className="mt-3 rounded-2xl bg-black/[0.03] p-3">
            {suggestions.source === "loading" ? <p className="text-sm text-muted">Thinking…</p> : null}
            {suggestions.source === "template" ? (
              <p className="mb-2 text-xs text-muted">No writing model is configured, so these are generic patterns.</p>
            ) : null}
            <ul className="space-y-1.5">
              {suggestions.suggestions.map((item) => (
                <li key={item.name}>
                  <label className="flex items-start gap-2 text-sm">
                    <input type="checkbox" className="mt-1" checked={picked.includes(item.name)}
                      onChange={(e) => setPicked((list) => (e.target.checked ? [...list, item.name] : list.filter((n) => n !== item.name)))} />
                    <span>
                      <span className="font-medium">{item.name}</span>
                      {item.rationale ? <span className="block text-xs text-muted">{item.rationale}</span> : null}
                    </span>
                  </label>
                </li>
              ))}
            </ul>
            {suggestions.suggestions.length ? (
              <PrimaryButton className="mt-3 px-3 py-1.5 text-xs" disabled={!picked.length || saving} onClick={addPicked}>
                Add {picked.length || ""} selected
              </PrimaryButton>
            ) : suggestions.source !== "loading" ? (
              <p className="text-sm text-muted">No new ideas. The branch already covers them.</p>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
