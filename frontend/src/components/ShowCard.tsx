"use client";

import Link from "next/link";
import { StatusBadge } from "@/components/Shell";
import { AuthedImage } from "@/components/media";
import { ShowSummary } from "@/lib/api";
import { formatIST } from "@/lib/labels";

/** One show on Home and on Shows: newest pictures, what is inside, and what comes next. */
export function ShowCard({ show }: { show: ShowSummary }) {
  const { counts } = show;
  const parts: [string, string, number][] = [
    ["ideas", "ideas", counts.ideas],
    ["scripts", "scripts", counts.scripts],
    ["videos", "videos", counts.videos],
  ];
  return (
    <article className="desk-card flex gap-4 p-4 transition hover:border-ink/40">
      <Link href={`/shows/${show.id}`} aria-label={`Open ${show.name}`} className="flex shrink-0 self-start">
        {show.covers.length ? (
          <AuthedImage path={`/api/episodes/${show.covers[0]}/media/thumbnail`} alt="" className="aspect-video w-28 rounded-lg object-cover sm:w-36" />
        ) : <span className="grid aspect-video w-28 sm:w-36 place-items-center rounded-lg bg-black/5 text-[10px] text-muted">No video</span>}
      </Link>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-lg font-semibold leading-snug"><Link className="hover:underline" href={`/shows/${show.id}`}>{show.name}</Link></h3>
          {show.status !== "active" ? <StatusBadge>{show.status}</StatusBadge> : null}
        </div>
        <p className="mt-0.5 text-xs text-muted">{show.rule || (show.id === "other" ? show.premise : "No fixed days")}</p>
        <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-sm">
          {parts.map(([tab, name, value]) => (
            <Link key={tab} className="hover:underline" href={`/shows/${show.id}?tab=${tab}`}>
              <span className="font-semibold">{value}</span> <span className="text-muted">{name}</span>
            </Link>
          ))}
        </p>
        {counts.waiting ? (
          <p className="mt-2"><Link href={`/shows/${show.id}?tab=videos`}><StatusBadge tone="accent">{counts.waiting} video{counts.waiting === 1 ? "" : "s"} need{counts.waiting === 1 ? "s" : ""} you</StatusBadge></Link></p>
        ) : null}
        {show.next_empty ? (
          <p className="mt-2 text-xs text-muted">
            First empty slot: <span className="text-ink">{formatIST(show.next_empty)}</span> ·{" "}
            <Link className="underline" href={`/new?show=${show.id}`}>make a video for it</Link>
          </p>
        ) : null}
      </div>
    </article>
  );
}
