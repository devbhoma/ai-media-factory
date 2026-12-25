"use client";

import Link from "next/link";
import { useState } from "react";
import { GhostButton, StatusBadge } from "@/components/Shell";
import { AuthedImage } from "@/components/media";
import { Episode } from "@/lib/api";
import { episodeStateLabel, episodeStateTone } from "@/lib/labels";

const FIRST = 6;
const WAITING = ["qc_passed", "approved_for_upload"];

/** Every video of one show, newest first, with the ones waiting for a decision in front. */
export function SeriesVideos({ episodes }: { episodes: Episode[] }) {
  const [all, setAll] = useState(false);
  if (!episodes.length) return <p className="mt-3 text-xs text-muted">No videos yet.</p>;

  const waiting = episodes.filter((row) => WAITING.includes(row.state));
  const ordered = [...waiting, ...episodes.filter((row) => !WAITING.includes(row.state))];
  const shown = all ? ordered : ordered.slice(0, FIRST);

  return (
    <div className="mt-4 border-t border-line pt-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium">
          Videos ({episodes.length})
          {waiting.length ? <span className="ml-2 font-normal text-muted">{waiting.length} waiting for you</span> : null}
        </p>
        {episodes.length > FIRST ? (
          <GhostButton onClick={() => setAll((value) => !value)}>{all ? "Show fewer" : `Show all ${episodes.length}`}</GhostButton>
        ) : null}
      </div>
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {shown.map((episode) => (
          <li key={episode.id}>
            <Link href={`/production/${episode.id}`} className="group block">
              {episode.has_thumbnail ? (
                <AuthedImage path={`/api/episodes/${episode.id}/media/thumbnail`} alt=""
                  className="aspect-[9/16] w-full rounded-xl object-cover transition group-hover:opacity-90" />
              ) : (
                <div className="grid aspect-[9/16] w-full place-items-center rounded-xl bg-black/5 text-[11px] text-muted">No picture</div>
              )}
              <p className="mt-1.5 line-clamp-2 text-xs font-medium group-hover:underline">{episode.title || "Untitled short"}</p>
              <span className="mt-1 inline-block">
                <StatusBadge tone={episodeStateTone(episode.state)}>{episodeStateLabel(episode.state)}</StatusBadge>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
