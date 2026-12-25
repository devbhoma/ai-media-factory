"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ShowTabs } from "@/components/ChannelTabs";
import { label, Series, SeriesForm, ShowIdea, useStudioShows } from "@/components/series";
import { ShowCard } from "@/components/ShowCard";
import { GhostButton, PageHeader, PrimaryButton } from "@/components/Shell";
import { api, getShows, ShowSummary } from "@/lib/api";

export default function ShowsPage() {
  const router = useRouter();
  const studio = useStudioShows();
  const { data, busy, run, notice } = studio;
  const [shows, setShows] = useState<ShowSummary[] | null>(null);
  const [ideas, setIdeas] = useState<ShowIdea[]>([]);
  const [creating, setCreating] = useState(false);

  const load = useCallback(() => getShows().then(setShows).catch(() => setShows([])), []);
  useEffect(() => {
    load();
  }, [load]);

  const real = (shows || []).filter((row) => row.id !== "other");
  const running = real.filter((row) => row.status === "active");
  const paused = real.filter((row) => row.status === "paused");
  const archived = real.filter((row) => row.status === "archived");
  const other = (shows || []).find((row) => row.id === "other");

  return (
    <div>
      <ShowTabs />
      <PageHeader kicker="Shows" title="Your shows" subtitle="Open a show to see its ideas, scripts, videos and characters in one place."
        action={
          <>
            <GhostButton disabled={!!busy} onClick={() => run("suggest", async () => {
              const result = await api<{ ideas: ShowIdea[] }>("/api/series/suggest", { method: "POST", body: JSON.stringify({ count: 4 }) });
              setIdeas(result.ideas);
              return result;
            }, (result) => (result.ideas.length ? `${result.ideas.length} show ideas below. Create the ones you like.` : "No usable ideas came back. Try again."))}>
              {busy === "suggest" ? "Thinking…" : "Suggest a show"}
            </GhostButton>
            <PrimaryButton onClick={() => setCreating((value) => !value)}>{creating ? "Close" : "+ New show"}</PrimaryButton>
          </>
        } />
      {notice}

      {creating ? (
        <div className="mb-6">
          <SeriesForm series={{ name: "", pillar: "stories", status: "active", cast_ids: [], seed_keywords: [] }}
            cast={data?.cast || []} pillars={data?.pillars || []} busy={!!busy} onCancel={() => setCreating(false)}
            onSave={async (values) => {
              const made = await run("create", () => api<Series>("/api/series", { method: "POST", body: JSON.stringify(values) }));
              if (made) router.push(`/shows/${made.id}?tab=ideas`);
            }} />
        </div>
      ) : null}

      {ideas.length ? (
        <div className="mb-6 grid grid-cols-1 gap-3 md:grid-cols-2">
          {ideas.map((idea, index) => (
            <article key={index} className="rounded-2xl border border-dashed border-ink/25 p-4">
              <p className="text-xs uppercase tracking-wide text-muted">Show idea · {label(idea.pillar)}</p>
              <h3 className="mt-1 font-semibold">{idea.name}</h3>
              <p className="text-sm">{idea.premise}</p>
              <p className="mt-2 text-xs text-muted">Characters: {idea.cast.map((c) => c.name).join(", ") || "none"}</p>
              <div className="mt-3 flex gap-2">
                <PrimaryButton disabled={!!busy} onClick={async () => {
                  const made = await run("create-idea", () => api<Series>("/api/series", { method: "POST", body: JSON.stringify(idea) }));
                  if (made) router.push(`/shows/${made.id}?tab=ideas`);
                }}>Create</PrimaryButton>
                <GhostButton onClick={() => setIdeas((list) => list.filter((_, i) => i !== index))}>No</GhostButton>
              </div>
            </article>
          ))}
        </div>
      ) : null}

      {shows === null ? <p role="status" className="text-muted">Loading shows…</p> : null}
      <Grid shows={running} />
      {paused.length ? <><h2 className="mb-2 mt-6 font-display text-2xl">Paused</h2><Grid shows={paused} /></> : null}
      {other ? <><h2 className="mb-2 mt-6 font-display text-2xl">Not in a show</h2><Grid shows={[other]} /></> : null}
      {archived.length ? (
        <details className="mt-6">
          <summary className="cursor-pointer text-sm text-muted">Archived shows ({archived.length})</summary>
          <p className="mb-3 mt-1 text-xs text-muted">Nothing new is made for these. Their videos stay on YouTube. Open one to bring it back.</p>
          <Grid shows={archived} />
        </details>
      ) : null}
    </div>
  );
}

function Grid({ shows }: { shows: ShowSummary[] }) {
  return <div className="grid grid-cols-1 gap-3 md:grid-cols-2">{shows.map((show) => <ShowCard key={show.id} show={show} />)}</div>;
}
