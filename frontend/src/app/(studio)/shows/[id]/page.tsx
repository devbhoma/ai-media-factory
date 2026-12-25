"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { Crumbs } from "@/components/ChannelTabs";
import { CastManager, SeriesForm, TopicResult, useStudioShows } from "@/components/series";
import { Banner, EmptyState, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { NOT_A_VIDEO, ShowVideos } from "@/components/ShowVideos";
import { api, Episode, getShows, ShowSummary } from "@/lib/api";
import { formatIST, relativeTime } from "@/lib/labels";
import { useRealtimeEvent, useRealtimeReconnect } from "@/lib/realtime";

type Card = {
  kind: "topic" | "story"; id: string; title: string; context: string; stage: string; stage_label: string;
  needs_you: boolean; href: string; updated_at: string | null;
};
type Board = { columns: { key: string; total: number; cards: Card[]; list_href: string }[] };
type Tab = "ideas" | "scripts" | "videos" | "characters" | "settings";

export default function ShowPage() {
  return (
    <Suspense fallback={<p role="status" className="text-muted">Loading the show…</p>}>
      <ShowDetail />
    </Suspense>
  );
}

function ShowDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const params = useSearchParams();
  const other = id === "other";
  const studio = useStudioShows();
  const { data, busy, run, notice } = studio;
  const [summary, setSummary] = useState<ShowSummary | null>(null);
  const [board, setBoard] = useState<Board | null>(null);
  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [error, setError] = useState("");
  const [skipped, setSkipped] = useState<TopicResult["rejected"]>([]);

  const load = useCallback(async () => {
    const scope = other ? "no_show=true" : `series_id=${id}`;
    try {
      const [shows, work, videos] = await Promise.all([
        getShows(), api<Board>(`/api/episodes-board?${scope}`), api<Episode[]>(`/api/episodes?${scope}`),
      ]);
      const mine = shows.find((row) => row.id === id) || null;
      setSummary(mine);
      setBoard(work);
      setEpisodes(videos.filter((row) => !NOT_A_VIDEO.includes(row.state)));
      setError(mine ? "" : "This show does not exist any more.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the show");
    }
  }, [id, other]);

  useEffect(() => {
    setSkipped([]);
    load();
  }, [load]);
  useRealtimeEvent(
    ["story.changed", "story_run.completed", "script_draft.completed", "script_draft.failed", "script.status_changed",
      "render.completed", "render.failed", "episode.state_changed", "publish.completed"] as const,
    () => load(),
  );
  useRealtimeReconnect(() => load());

  const crumbs = <Crumbs items={[{ label: "Shows", href: "/shows" }, { label: summary?.name || "Show" }]} />;
  if (!summary || !board) return <div>{crumbs}{error ? <Banner tone="bad">{error}</Banner> : <p role="status" className="text-muted">Loading the show…</p>}</div>;

  const series = data?.series.find((row) => row.id === id);
  const column = (key: string) => board.columns.find((row) => row.key === key)!;
  const ideas = [...column("ideas").cards, ...column("stories").cards];
  const scripts = column("scripts").cards;
  const tabs: [Tab, string, number | null][] = [
    ["ideas", "Ideas", summary.counts.ideas], ["scripts", "Scripts", summary.counts.scripts], ["videos", "Videos", episodes.length],
    ...(other ? [] : [["characters", "Characters", series?.cast_ids.length ?? null], ["settings", "Show settings", null]] as [Tab, string, number | null][]),
  ];
  const wanted = params.get("tab") as Tab | null;
  const tab: Tab = tabs.some(([key]) => key === wanted) ? wanted! : episodes.length ? "videos" : "ideas";
  const newVideo = other ? "/new" : `/new?show=${id}`;
  const setStatus = (status: ShowSummary["status"], text: string) => run("status", async () => {
    await api(`/api/series/${id}`, { method: "PATCH", body: JSON.stringify({ status }) });
    await load();
  }, () => text);

  async function moreIdeas() {
    await run("ideas", async () => {
      const result = await api<TopicResult>(`/api/series/${id}/topics`, { method: "POST", body: JSON.stringify({ count: 6 }) });
      setSkipped(result.rejected);
      await load();
      return result;
    }, (result) => `Added ${result.created.length} new ideas.`);
  }

  return (
    <div>
      {crumbs}
      <PageHeader kicker={other ? "Not in a show" : summary.status === "active" ? "Show" : `Show · ${summary.status}`} title={summary.name}
        subtitle={summary.premise}
        action={summary.status === "active" ? (
          <Link className="rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white hover:opacity-90" href={newVideo}>+ New video</Link>
        ) : (
          <PrimaryButton disabled={!!busy} onClick={() => setStatus("active", "The show is running again.")}>Bring it back</PrimaryButton>
        )} />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {notice}

      {!other ? (
        <p className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted">
          <span>{summary.rule ? <>Goes live: <span className="text-ink">{summary.rule}</span></> : "No fixed days"}</span>
          {summary.next_video?.episode_id ? (
            <span>Next: <Link className="text-ink underline" href={`/production/${summary.next_video.episode_id}`}>{summary.next_video.title || "Untitled"}</Link>, {formatIST(summary.next_video.at)}</span>
          ) : null}
          {summary.next_empty ? <span>First empty slot: <Link className="text-ink underline" href="/calendar">{formatIST(summary.next_empty)}</Link></span> : null}
        </p>
      ) : null}

      <nav aria-label="Parts of this show" className="-mx-1 mb-5 flex gap-1 overflow-x-auto overflow-y-hidden border-b border-line px-1">
        {tabs.map(([key, name, count]) => (
          <Link key={key} href={`/shows/${id}?tab=${key}`} scroll={false} aria-current={tab === key ? "page" : undefined}
            className={`shrink-0 border-b-2 px-3 py-2 text-sm ${tab === key ? "border-accent font-semibold text-ink" : "border-transparent text-muted hover:text-ink"}`}>
            {name}{count !== null ? <span className="ml-1 font-normal text-muted">{count}</span> : null}
          </Link>
        ))}
      </nav>

      {tab === "ideas" ? (
        <section>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm text-muted">Episode ideas that are not a script yet.</p>
            {!other && summary.status === "active" ? (
              <GhostButton disabled={!!busy} onClick={moreIdeas}>{busy === "ideas" ? "Thinking of ideas…" : "Get 6 new ideas"}</GhostButton>
            ) : null}
          </div>
          {ideas.length ? (
            <ul className="space-y-2">
              {ideas.map((card) => (
                <WorkRow key={`${card.kind}-${card.id}`} card={card}>
                  {card.kind === "topic" ? (
                    <>
                      <PrimaryButton className="px-3 py-1.5 text-xs" disabled={!!busy} onClick={async () => {
                        const ok = await run(`use-${card.id}`, async () => {
                          if (card.stage === "new") await api(`/api/topics/${card.id}/accept`, { method: "POST" });
                          return true;
                        });
                        if (ok) router.push(`/new?idea=${card.id}${other ? "" : `&show=${id}`}`);
                      }}>Make this video</PrimaryButton>
                      <GhostButton className="px-3 py-1.5 text-xs" disabled={!!busy} onClick={() => run(`drop-${card.id}`, async () => {
                        await api(`/api/topics/${card.id}/dismiss`, { method: "POST" });
                        await load();
                      }, () => `Removed “${card.title}”.`)}>Not this one</GhostButton>
                    </>
                  ) : <Go href={card.href}>{card.stage === "story_review" ? "Read the story" : "Open"}</Go>}
                </WorkRow>
              ))}
            </ul>
          ) : <EmptyState title="No ideas waiting" description={other ? "Ideas outside a show appear here." : "Get new ideas, or start a video from your own idea."}
                action={<Go href={newVideo}>Start from my own idea</Go>} />}
          {summary.counts.ideas > ideas.length ? <More href={`/topics${other ? "" : `?show=${id}`}`} /> : null}
          {skipped.length ? (
            <details className="mt-3 text-xs text-muted">
              <summary className="cursor-pointer">{skipped.length} ideas were skipped</summary>
              <ul className="list-disc pl-5">{skipped.map((item, index) => <li key={index}>{item.title}: {item.reason}</li>)}</ul>
            </details>
          ) : null}
        </section>
      ) : null}

      {tab === "scripts" ? (
        <section>
          <p className="mb-3 text-sm text-muted">Scripts being written, to check, or ready to become a video.</p>
          {scripts.length ? (
            <ul className="space-y-2">{scripts.map((card) => <WorkRow key={card.id} card={card}><Go href={card.href}>{card.needs_you ? "Check it" : "Open"}</Go></WorkRow>)}</ul>
          ) : <EmptyState title="No scripts waiting" description="A script appears here once you choose an idea to make." action={<Go href={`/shows/${id}?tab=ideas`}>See the ideas</Go>} />}
          {summary.counts.scripts > scripts.length ? <More href={`/scripts${other ? "" : `?show=${id}`}`} /> : null}
        </section>
      ) : null}

      {tab === "videos" ? (
        episodes.length ? <ShowVideos episodes={episodes} />
          : <EmptyState title="No videos yet" description="Pick an idea and make the first one." action={<Go href={`/shows/${id}?tab=ideas`}>See the ideas</Go>} />
      ) : null}

      {tab === "characters" && series ? <CastManager show={series} studio={studio} /> : null}

      {tab === "settings" && series ? (
        <div className="space-y-4">
          <SeriesForm key={series.id} series={series} cast={data?.cast || []} pillars={data?.pillars || []} busy={!!busy}
            onCancel={() => router.push(`/shows/${id}`)}
            onSave={(values) => run("save", async () => {
              await api(`/api/series/${id}`, { method: "PATCH", body: JSON.stringify(values) });
              await load();
            }, () => "Show saved.")} />
          <section className="desk-card flex flex-wrap items-center gap-2 p-5">
            <p className="mr-auto max-w-md text-sm text-muted">Pause stops new videos for a while. Archive also takes the show off your lists. Its videos stay on YouTube either way.</p>
            <GhostButton disabled={!!busy} onClick={() => run("long", async () => {
              const ready = await api<{ episodes: { episode_id: string }[]; min_episodes: number }>(`/api/series/${id}/compilation`);
              if (ready.episodes.length < ready.min_episodes) {
                throw new Error(`A long video needs ${ready.min_episodes} finished Shorts of this show; ${ready.episodes.length} are ready.`);
              }
              if (!window.confirm(`Make one 16:9 long video from ${ready.episodes.length} finished Shorts of “${series.name}”?`)) return null;
              return api<{ episode_id: string }>(`/api/series/${id}/compilation`, { method: "POST", body: JSON.stringify({}) });
            }, (result) => (result ? "Building the long video. It appears under Videos when ready." : ""))}>
              {busy === "long" ? "Starting…" : "Make a long video"}
            </GhostButton>
            {summary.status === "active" ? <GhostButton disabled={!!busy} onClick={() => setStatus("paused", "The show is paused.")}>Pause</GhostButton>
              : <GhostButton disabled={!!busy} onClick={() => setStatus("active", "The show is running again.")}>Start again</GhostButton>}
            {summary.status !== "archived" ? <GhostButton disabled={!!busy} onClick={() => setStatus("archived", "The show is archived. You can bring it back any time.")}>Archive</GhostButton> : null}
          </section>
        </div>
      ) : null}
    </div>
  );
}

function WorkRow({ card, children }: { card: Card; children: React.ReactNode }) {
  return (
    <li className="desk-card flex flex-wrap items-center gap-3 p-4">
      <div className="min-w-0 flex-1 basis-64">
        <Link className="font-semibold leading-snug hover:underline" href={card.href}>{card.title}</Link>
        {card.context && card.context !== card.title ? <p className="line-clamp-2 text-sm text-muted">{card.context}</p> : null}
        <p className="mt-1.5 flex items-center gap-2 text-xs text-muted">
          <StatusBadge tone={card.needs_you ? "accent" : "neutral"}>{card.stage_label}</StatusBadge>
          {card.updated_at ? relativeTime(card.updated_at) : null}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">{children}</div>
    </li>
  );
}

function Go({ href, children }: { href: string; children: React.ReactNode }) {
  return <Link className="rounded-full border border-line bg-card px-3 py-1.5 text-xs font-medium hover:border-ink/40" href={href}>{children}</Link>;
}

function More({ href }: { href: string }) {
  return <p className="mt-3 text-center"><Link className="text-sm underline" href={href}>See the full list</Link></p>;
}
