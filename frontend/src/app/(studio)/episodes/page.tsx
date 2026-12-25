"use client";

import Link from "next/link";
import { ShowFilter, useShow, withShow } from "@/components/ShowFilter";
import { useCallback, useEffect, useState } from "react";
import { Banner, GhostButton, PageHeader, StatusBadge } from "@/components/Shell";
import { api } from "@/lib/api";
import { relativeTime } from "@/lib/labels";
import { useRealtimeEvent, useRealtimeReconnect } from "@/lib/realtime";

import { WorkTabs } from "@/components/ChannelTabs";
type Card = {
  kind: "topic" | "story";
  id: string;
  title: string;
  context: string;
  series: string | null;
  stage: string;
  stage_label: string;
  needs_you: boolean;
  score: number | null;
  flags: number;
  href: string;
  updated_at: string | null;
};
type Column = { key: string; label: string; total: number; cards: Card[]; list_href: string };
type Board = { columns: Column[]; needs_you: number };

export default function EpisodesPage() {
  const [board, setBoard] = useState<Board | null>(null);
  const [onlyMine, setOnlyMine] = useState(false);
  const [error, setError] = useState("");

  const [show] = useShow();
  const load = useCallback(async () => {
    try {
      setBoard(await api<Board>(withShow("/api/episodes-board", show)));
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the board");
    }
  }, [show]);

  useEffect(() => {
    load();
  }, [load]);
  useRealtimeEvent(
    ["story.changed", "story_run.completed", "script_draft.completed", "script_draft.failed", "render.completed", "render.failed", "publish.completed"] as const,
    () => load(),
  );
  useRealtimeReconnect(() => load());

  return (
    <div>
      <WorkTabs />
      <PageHeader
        kicker="All work"
        title="Board"
        subtitle="Every idea, story, script and video of every show, by stage. Open a card to see that episode from idea to video."
        action={<><ShowFilter /><GhostButton onClick={() => setOnlyMine((value) => !value)}>{onlyMine ? "Show everything" : `Only what needs you${board ? ` (${board.needs_you})` : ""}`}</GhostButton></>}
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      <div className="-mx-1 flex snap-x gap-3 overflow-x-auto px-1 pb-3 lg:grid lg:grid-cols-5 lg:overflow-visible">
        {board?.columns.map((column) => {
          const cards = onlyMine ? column.cards.filter((card) => card.needs_you) : column.cards;
          return (
            <section key={column.key} className="w-72 shrink-0 snap-start rounded-2xl bg-black/[0.03] p-2 lg:w-auto">
              <div className="mb-2 flex items-center justify-between px-1">
                <h2 className="text-sm font-semibold">{column.label} <span className="font-normal text-muted">{column.total}</span></h2>
                <Link className="text-[11px] text-muted underline" href={column.list_href}>Full list</Link>
              </div>
              <div className="space-y-2">
                {cards.map((card) => (
                  <Link key={`${card.kind}-${card.id}`} href={card.href}
                    className={`block rounded-xl border bg-card p-3 text-sm shadow-sm hover:border-ink/40 ${card.needs_you ? "border-accent/60" : "border-line"}`}>
                    <div className="flex items-start justify-between gap-2">
                      <p className="font-medium leading-snug">{card.title}</p>
                      {card.needs_you ? <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-accent" aria-label="Needs you" /> : null}
                    </div>
                    {card.context && card.context !== card.title ? <p className="mt-0.5 line-clamp-2 text-xs text-muted">{card.context}</p> : null}
                    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
                      <StatusBadge tone={card.needs_you ? "accent" : "neutral"}>{card.stage_label}</StatusBadge>
                      {card.series ? <span>· {card.series}</span> : null}
                      {card.score !== null ? <span>· {card.score}</span> : null}
                      {card.flags ? <span className="text-warn">· {card.flags} flag{card.flags > 1 ? "s" : ""}</span> : null}
                      {card.updated_at ? <span>· {relativeTime(card.updated_at)}</span> : null}
                    </div>
                  </Link>
                ))}
                {cards.length === 0 ? <p className="px-1 py-4 text-center text-xs text-muted">Nothing here</p> : null}
                {column.total > column.cards.length && !onlyMine ? (
                  <Link className="block px-1 text-center text-xs text-muted underline" href={column.list_href}>
                    {column.total - column.cards.length} more in the full list
                  </Link>
                ) : null}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
