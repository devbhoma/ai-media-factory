"use client";

import Link from "next/link";
import { useState } from "react";
import { GhostButton, StatusBadge } from "@/components/Shell";
import { AuthedImage } from "@/components/media";
import { Episode } from "@/lib/api";
import { episodeStateLabel, episodeStateTone } from "@/lib/labels";

const FIRST = 24;
/** States that wait for a decision from the owner. */
export const WAITING = ["qc_passed", "qc_failed", "failed", "approved_for_upload"];
/** An episode row exists as soon as there is a script; these are not videos yet. */
export const NOT_A_VIDEO = ["draft", "script_approved"];

const FILTERS: { key: string; label: string; match: (state: string) => boolean }[] = [
  { key: "all", label: "All", match: () => true },
  { key: "waiting", label: "Needs you", match: (state) => WAITING.includes(state) },
  { key: "scheduled", label: "Scheduled", match: (state) => state === "scheduled" },
  { key: "published", label: "Published", match: (state) => ["public", "unlisted", "uploaded_private"].includes(state) },
];

/** Every video of one show, newest first, with the ones waiting for a decision in front. */
export function ShowVideos({ episodes }: { episodes: Episode[] }) {
  const [all, setAll] = useState(false);
  const [filter, setFilter] = useState("all");
  const count = (key: string) => episodes.filter((row) => FILTERS.find((f) => f.key === key)!.match(row.state)).length;
  const rows = episodes.filter((row) => FILTERS.find((f) => f.key === filter)!.match(row.state));
  const ordered = [...rows.filter((row) => WAITING.includes(row.state)), ...rows.filter((row) => !WAITING.includes(row.state))];
  const shown = all ? ordered : ordered.slice(0, FIRST);

  return (
    <div>
      <div className="mb-3 flex flex-wrap gap-1.5">
        {FILTERS.filter((row) => row.key === "all" || count(row.key)).map((row) => (
          <button key={row.key} type="button" onClick={() => setFilter(row.key)} aria-pressed={filter === row.key}
            className={`rounded-full border px-3 py-1 text-xs ${filter === row.key ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted hover:border-ink/40"}`}>
            {row.label} ({count(row.key)})
          </button>
        ))}
      </div>
      <ul className="grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 lg:grid-cols-4">
        {shown.map((episode) => (
          <li key={episode.id}>
            <Link href={`/production/${episode.id}`} className="group block">
              {episode.has_thumbnail ? (
                <AuthedImage path={`/api/episodes/${episode.id}/media/thumbnail`} alt=""
                  className="aspect-video w-full rounded-xl object-cover transition group-hover:opacity-90" />
              ) : (
                <div className="grid aspect-video w-full place-items-center rounded-xl bg-black/5 text-[11px] text-muted">No picture</div>
              )}
              <p className="mt-1.5 line-clamp-2 text-xs font-medium group-hover:underline">{episode.title || "Untitled short"}</p>
              <span className="mt-1 inline-block">
                <StatusBadge tone={episodeStateTone(episode.state)}>{episodeStateLabel(episode.state)}</StatusBadge>
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {ordered.length > FIRST ? (
        <div className="mt-4 text-center">
          <GhostButton onClick={() => setAll((value) => !value)}>{all ? "Show fewer" : `Show all ${ordered.length}`}</GhostButton>
        </div>
      ) : null}
    </div>
  );
}
