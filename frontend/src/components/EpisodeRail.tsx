"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { formatIST } from "@/lib/labels";

type Stage = { key: string; label: string; state: "done" | "attention" | "current" | "todo"; href: string; note: string };
export type Chain = {
  show: { id: string; name: string } | null;
  episode_no: number | null;
  title: string;
  template: { id: string; name: string } | null;
  slot: string | null;
  ids: { topic: string; story: string | null; script: string | null; episode: string | null };
  stages: Stage[];
  current: string | null;
};

const STATE_STYLE: Record<Stage["state"], string> = {
  done: "border-good/30 bg-[#eef8f2] text-good",
  attention: "border-accent/40 bg-accent/10 text-accent",
  current: "border-warn/40 bg-[#fff6e8] text-warn",
  todo: "border-line bg-card text-muted",
};
const STATE_MARK: Record<Stage["state"], string> = { done: "✓", attention: "●", current: "◔", todo: "○" };
const STATE_HINT: Record<Stage["state"], string> = { done: "done", attention: "needs you", current: "in progress", todo: "not started" };

/** The same header on every page of one episode: which show, which episode, and where it is in the pipeline. */
export function EpisodeRail({ kind, id, active }: { kind: "topic" | "story" | "script" | "episode"; id: string; active: "idea" | "story" | "script" | "video" | "publish" }) {
  const [chain, setChain] = useState<Chain | null>(null);

  useEffect(() => {
    let live = true;
    api<Chain>(`/api/chain/${kind}/${id}`).then((data) => live && setChain(data)).catch(() => live && setChain(null));
    return () => {
      live = false;
    };
  }, [kind, id]);

  if (!chain) return null;
  return (
    <nav aria-label="Where this episode is" className="mb-4 space-y-2 rounded-2xl border border-line bg-card px-4 py-3">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
        <Link className="underline-offset-2 hover:underline" href="/shows">Shows</Link>
        <span aria-hidden>›</span>
        {chain.show ? (
          <>
            <Link className="font-medium text-ink underline-offset-2 hover:underline" href={`/shows/${chain.show.id}`}>
              {chain.show.name}
            </Link>
            <span aria-hidden>›</span>
            <span>{chain.episode_no ? `Episode ${chain.episode_no}` : "New episode"}</span>
          </>
        ) : (
          <Link className="font-medium text-ink underline-offset-2 hover:underline" href="/shows/other">Other videos</Link>
        )}
        {chain.template ? <span className="rounded-full bg-black/5 px-2 py-0.5">{chain.template.name}</span> : null}
        {chain.slot ? <span className="rounded-full bg-black/5 px-2 py-0.5">Goes out {formatIST(chain.slot)}</span> : null}
      </p>
      <ol className="flex gap-1.5 overflow-x-auto pb-0.5 sm:gap-2">
        {chain.stages.map((stage, index) => {
          const here = stage.key === active;
          return (
            <li key={stage.key} className="flex shrink-0 items-center gap-1.5 sm:gap-2">
              <Link
                href={stage.href}
                aria-current={here ? "step" : undefined}
                title={`${stage.label}: ${STATE_HINT[stage.state]}${stage.note ? ` (${stage.note})` : ""}`}
                className={`flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${STATE_STYLE[stage.state]} ${here ? "ring-2 ring-ink/70" : "hover:border-ink/40"}`}
              >
                <span aria-hidden>{STATE_MARK[stage.state]}</span>
                {stage.label}
                {stage.state === "attention" ? <span className="hidden text-[10px] font-normal sm:inline">needs you</span> : null}
              </Link>
              {index < chain.stages.length - 1 ? <span aria-hidden className="text-muted">—</span> : null}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
