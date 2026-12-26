"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Crumbs } from "@/components/ChannelTabs";
import { Banner, GhostButton, PageHeader, PrimaryButton } from "@/components/Shell";
import { TemplateThumb, engineLabel, isTemplate, renderTimeLabel } from "@/components/templates";
import { api, ContentTemplate } from "@/lib/api";

type SeriesRow = { id: string; name: string; status: string; template_id: string | null };
type Text = { title: string; description: string };
type Idea = Text & { topic_id?: string };
type What = "ideas" | "fill" | "title" | "description";

const IDEA_LIMIT = 40;
const small = "rounded-full border border-line bg-card px-3 py-1 text-xs hover:border-ink/40 disabled:opacity-40";

export function NewVideoForm({ show, ideaId }: { show: string; ideaId: string }) {
  const router = useRouter();
  // null: not chosen yet; "": a one-off video outside every show.
  const [seriesId, setSeriesId] = useState<string | null>(show || (ideaId ? "" : null));
  const [series, setSeries] = useState<SeriesRow[]>([]);
  const [templates, setTemplates] = useState<ContentTemplate[]>([]);
  const [templateId, setTemplateId] = useState("");
  const [saved, setSaved] = useState<Idea[]>([]);
  const [fresh, setFresh] = useState<Idea[]>([]);
  const [blocked, setBlocked] = useState("");
  const [hint, setHint] = useState("");
  const [text, setText] = useState<Text>({ title: "", description: "" });
  const [undo, setUndo] = useState<{ title: string[]; description: string[] }>({ title: [], description: [] });
  const [topicId, setTopicId] = useState(ideaId);
  const [writing, setWriting] = useState(Boolean(ideaId));
  const [spare, setSpare] = useState<Partial<Record<What, { from: string; options: Text[] }>>>({});
  const [working, setWorking] = useState<What | "">("");
  const [guidance, setGuidance] = useState("");
  const [stories, setStories] = useState(1);
  const [error, setError] = useState("");
  const [similar, setSimilar] = useState<"" | "review" | "render">("");
  const [starting, setStarting] = useState<"" | "review" | "render">("");
  const request = useRef(0); // answers for a show the owner has left are ignored
  const seen = useRef<string[]>([]);
  const titleBox = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api<ContentTemplate[]>("/api/templates?kind=template").then((rows) => setTemplates(rows.filter(isTemplate))).catch(() => {});
    api<{ series: SeriesRow[] }>("/api/series").then((data) => setSeries(data.series.filter((s) => s.status === "active" || s.id === show)))
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load the shows"));
  }, [show]);

  useEffect(() => {
    if (!ideaId) return;
    api<{ title: string; angle: string | null; description: string | null }>(`/api/topics/${ideaId}`)
      .then((row) => setText((now) => (now.title || now.description ? now : { title: row.title, description: (row.angle || row.description || "").slice(0, 600) })))
      .catch(() => setTopicId(""));
  }, [ideaId]);

  useEffect(() => {
    if (seriesId === null) return;
    let current = true;
    api<{ blocked: string; ideas: Idea[] }>(`/api/new-video/ideas${seriesId ? `?series_id=${seriesId}` : ""}`)
      .then((data) => {
        if (!current) return;
        setSaved(data.ideas);
        setBlocked(data.blocked);
      })
      .catch((err) => current && setError(err instanceof Error ? err.message : "Could not load the ideas"));
    return () => {
      current = false;
    };
  }, [seriesId]);

  function chooseShow(id: string) {
    if (id === seriesId) return;
    request.current += 1;
    seen.current = [];
    setSeriesId(id);
    setSaved([]);
    setFresh([]);
    setBlocked("");
    setSpare({});
    setWorking("");
    setTemplateId("");
    setError("");
    if (topicId) {
      // A saved idea belongs to its own show; typed text is the owner's and stays.
      setTopicId("");
      setText({ title: "", description: "" });
      setUndo({ title: [], description: [] });
      setWriting(false);
    }
  }

  /** Put new text in, keeping what it replaces so ↶ can bring it back. */
  function replace(next: Partial<Text>) {
    const keys = (["title", "description"] as const).filter((key) => next[key] !== undefined && next[key] !== text[key]);
    setUndo((past) => {
      const out = { ...past };
      for (const key of keys) if (text[key].trim()) out[key] = [...past[key].slice(-9), text[key]];
      return out;
    });
    setText((now) => ({ ...now, ...next }));
  }

  function bringBack(key: keyof Text) {
    const last = undo[key][undo[key].length - 1];
    if (last === undefined) return;
    setUndo((past) => ({ ...past, [key]: past[key].slice(0, -1) }));
    setText((now) => ({ ...now, [key]: last }));
  }

  function use(idea: Idea) {
    if (working && working !== "ideas") {
      request.current += 1; // a rewrite of the previous text must not land on this idea
      setWorking("");
    }
    replace({ title: idea.title, description: idea.description });
    setTopicId(idea.topic_id || "");
    setSpare({});
    setWriting(true);
  }

  async function ask(what: What) {
    const id = ++request.current;
    // Rewrites come three at a time: the next click shows the next one without waiting, while the other box is the same.
    const from = JSON.stringify([hint, what === "title" ? text.description : what === "description" ? text.title : [text.title, text.description]]);
    const ready = spare[what];
    if (what !== "ideas" && what !== "fill" && ready?.from === from && ready.options.length) {
      replace({ [what]: ready.options[0][what] });
      setSpare((now) => ({ ...now, [what]: { from, options: ready.options.slice(1) } }));
      return;
    }
    setWorking(what);
    setError("");
    try {
      const avoid = seen.current.slice(-IDEA_LIMIT);
      const { options } = await api<{ options: Text[] }>("/api/new-video/suggest", {
        method: "POST",
        body: JSON.stringify({ series_id: seriesId || null, topic_id: topicId || null, what, title: text.title, description: text.description, hint, avoid }),
      });
      if (id !== request.current) return;
      seen.current.push(...options.map((o) => o.title));
      if (what === "ideas") {
        setFresh(options);
      } else {
        const [first, ...rest] = options;
        latest.current(what === "fill" ? first : { [what]: first[what] });
        if (what !== "fill") setSpare((now) => ({ ...now, [what]: { from, options: rest } }));
      }
    } catch (err) {
      if (id === request.current) setError(err instanceof Error ? err.message : "Could not write that");
    } finally {
      if (id === request.current) setWorking("");
    }
  }
  // The owner may type while the AI works: replace what is in the box when the answer arrives, not when it was asked.
  const latest = useRef(replace);
  latest.current = replace;

  async function start(then: "review" | "render", allowSimilar = false) {
    setStarting(then);
    setError("");
    setSimilar("");
    try {
      const result = await api<{ topic_id: string }>("/api/new-video", {
        method: "POST",
        body: JSON.stringify({
          idea: text.title.trim(), description: text.description.trim(), topic_id: topicId || null, template_id: templateId || null,
          series_id: seriesId || null, guidance, ideas: stories, pick_story: stories > 1 ? "me" : "best", after_script: then,
          allow_similar: allowSimilar,
        }),
      });
      router.push(`/new?topic=${result.topic_id}`);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not start";
      setError(message);
      if (message.startsWith("Very similar")) setSimilar(then);
      setStarting("");
    }
  }

  const channelDefault = templates.find((t) => t.is_default);
  const showRow = series.find((s) => s.id === seriesId);
  const showLook = showRow?.template_id || "";
  const look = templateId || showLook || channelDefault?.id || "";
  const lookName = templates.find((t) => t.id === look)?.name;
  const ready = text.title.trim().length >= 3 && seriesId !== null && !blocked;
  const anyText = Boolean(text.title.trim() || text.description.trim());

  const ideaList = (ideas: Idea[], label: string) => ideas.length ? (
    <fieldset className="mt-4">
      <legend className="text-xs uppercase tracking-[0.18em] text-muted">{label}</legend>
      <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
        {ideas.map((idea) => {
          const on = idea.topic_id ? topicId === idea.topic_id : !topicId && text.title === idea.title;
          return (
            <button key={idea.topic_id || idea.title} type="button" aria-pressed={on} onClick={() => use(idea)}
              className={`rounded-xl border p-3 text-left text-sm ${on ? "border-accent bg-accent/5" : "border-line bg-card hover:border-ink/40"}`}>
              <span className="block font-medium">{idea.title}</span>
              <span className="mt-0.5 line-clamp-3 block text-muted">{idea.description}</span>
            </button>
          );
        })}
      </div>
    </fieldset>
  ) : null;

  const tools = (key: "title" | "description", name: string) => (
    <span className="flex gap-1.5">
      <button type="button" className={small} disabled={Boolean(working) || !(key === "title" ? anyText : text.title.trim().length >= 3)} onClick={() => ask(key)}>
        {working === key ? "Writing…" : `↻ New ${name}`}
      </button>
      <button type="button" className={small} disabled={!undo[key].length} aria-label={`Bring back the previous ${name}`} onClick={() => bringBack(key)}>↶ Undo</button>
    </span>
  );

  return (
    <div>
      <Crumbs items={[{ label: "Shows", href: "/shows" }, ...(showRow ? [{ label: showRow.name, href: `/shows/${showRow.id}` }] : []), { label: "New video" }]} />
      <PageHeader kicker="Make" title="New video" subtitle="Choose a show, click an idea, click a button. Typing is optional." />
      <div className="space-y-4">
        <section className="desk-card p-5">
          <h2 className="font-display text-2xl">1 · Show</h2>
          <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Show">
            {[...series, { id: "", name: "No show (one-off)" }].map((row) => (
              <button key={row.id || "none"} type="button" aria-pressed={seriesId === row.id} disabled={Boolean(starting)} onClick={() => chooseShow(row.id)}
                className={`rounded-full border px-4 py-2 text-sm ${seriesId === row.id ? "border-ink bg-ink text-paper" : "border-line bg-card hover:border-ink/40"}`}>
                {row.name}
              </button>
            ))}
          </div>
          {blocked ? <p className="mt-3 text-sm text-warn" role="status">{blocked}</p>
            : seriesId !== null && lookName ? <p className="mt-3 text-sm text-muted">Look: {lookName}{templateId ? " (your choice)" : ""}. You can change it in More options.</p> : null}
        </section>

        {seriesId !== null && !blocked ? (
          <>
            <section className="desk-card p-5">
              <h2 className="font-display text-2xl">2 · Idea</h2>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <PrimaryButton type="button" disabled={Boolean(working)} onClick={() => ask("ideas")}>
                  {working === "ideas" ? "Writing ideas…" : fresh.length ? "↻ 5 different ideas" : "✨ Suggest ideas"}
                </PrimaryButton>
                <GhostButton type="button" onClick={() => {
                  if (topicId || fresh.some((idea) => idea.title === text.title)) {
                    replace({ title: "", description: "" });
                    setTopicId("");
                  }
                  setWriting(true);
                  setTimeout(() => titleBox.current?.focus(), 0);
                }}>Write my own</GhostButton>
                <input className="field min-w-[200px] flex-1 !w-auto" aria-label="Hint for the AI (optional)" placeholder="Hint (optional): exams, funnier…" value={hint} maxLength={300}
                  onChange={(e) => setHint(e.target.value)} />
              </div>
              {working === "ideas" ? <p className="mt-2 text-sm text-muted" role="status">This takes about a minute on this Mac. You can click a saved idea or type while you wait.</p> : null}
              {ideaList(fresh, "New ideas")}
              {ideaList(saved, "Saved ideas")}
              {!fresh.length && !saved.length && working !== "ideas" && !writing ? (
                <p className="mt-3 text-sm text-muted">No saved ideas here. Click Suggest ideas, or write your own.</p>
              ) : null}
            </section>

            {writing || anyText ? (
              <section className="desk-card space-y-4 p-5">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h2 className="font-display text-2xl">3 · Title and story</h2>
                  <button type="button" className={small} disabled={Boolean(working) || !anyText} onClick={() => ask("fill")}
                    title="Type a few words, then let the app write the title and the story from them">
                    {working === "fill" ? "Writing…" : "✨ Fill both from my words"}
                  </button>
                </div>
                <div>
                  <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                    <label className="text-sm font-medium" htmlFor="video-title">Title</label>
                    {tools("title", "title")}
                  </div>
                  <input id="video-title" ref={titleBox} className="field" placeholder="A title, or just a few words: Bunty exam mobile" value={text.title} maxLength={300}
                    onChange={(e) => setText({ ...text, title: e.target.value })} />
                </div>
                <div>
                  <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                    <label className="text-sm font-medium" htmlFor="video-story">What happens</label>
                    {tools("description", "story")}
                  </div>
                  <textarea id="video-story" className="field" rows={3} maxLength={600} placeholder="Two or three sentences (optional)" value={text.description}
                    onChange={(e) => setText({ ...text, description: e.target.value })} />
                </div>
              </section>
            ) : null}

            <details className="desk-card p-5">
              <summary className="cursor-pointer font-medium">More options</summary>
              <label className="mt-4 block text-sm font-medium">The story must have
                <textarea className="field mt-1" rows={2} maxLength={600} placeholder="Optional" value={guidance} onChange={(e) => setGuidance(e.target.value)} />
              </label>
              <label className="mt-4 block text-sm font-medium">Stories to write
                <select className="field mt-1 sm:max-w-xs" value={stories} onChange={(e) => setStories(Number(e.target.value))}>
                  <option value={1}>One, then the script</option>
                  {[2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}, and I pick one</option>)}
                </select>
              </label>
              <p className="mt-4 text-sm font-medium">Look</p>
              <div className="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
                {templates.map((t) => (
                  <button key={t.id} type="button" aria-pressed={look === t.id} onClick={() => setTemplateId(t.id === templateId ? "" : t.id)}
                    className={`rounded-xl border p-2 text-left text-xs ${look === t.id ? "border-accent ring-2 ring-accent/30" : "border-line"}`}>
                    <TemplateThumb template={t} />
                    <span className="mt-1 block text-sm font-medium">{t.name}</span>
                    <span className="block text-muted">{engineLabel(t.engine)}</span>
                    <span className="block text-muted">
                      {t.id === showLook ? "This show's look · " : t.id === channelDefault?.id ? "Channel default · " : ""}{renderTimeLabel(t.est_render_s)}
                    </span>
                  </button>
                ))}
              </div>
            </details>
          </>
        ) : null}

        {error ? (
          <Banner tone="bad">
            {error}
            {similar ? <button className="ml-2 underline" type="button" onClick={() => start(similar, true)}>Make it anyway</button> : null}
          </Banner>
        ) : null}

        {seriesId !== null && !blocked ? (
          <div>
            <div className="flex flex-wrap justify-end gap-2">
              <GhostButton type="button" disabled={!ready || Boolean(starting)} onClick={() => start("render")}>
                {starting === "render" ? "Starting…" : "Make the complete video"}
              </GhostButton>
              <PrimaryButton type="button" disabled={!ready || Boolean(starting)} onClick={() => start("review")}>
                {starting === "review" ? "Starting…" : "Write the script, I will check it"}
              </PrimaryButton>
            </div>
            <p className="mt-2 text-right text-xs text-muted">
              {ready ? "Nothing is published without you." : "Click an idea or write a title first."}
            </p>
          </div>
        ) : null}
      </div>
    </div>
  );
}
