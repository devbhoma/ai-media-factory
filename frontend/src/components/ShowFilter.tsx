"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

export type ShowRef = { id: string; name: string } | null | undefined;
type SeriesRow = { id: string; name: string; status: string };

const EVENT = "studio-show-change";

function fromUrl(): string | null {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get("show");
}

/** Put a show choice in the address and tell every list on the page. "" means all shows. */
export function chooseShow(id: string) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("show", id);
  else url.searchParams.delete("show");
  window.history.replaceState(null, "", url.toString());
  window.dispatchEvent(new Event(EVENT));
}

/** The show the lists are narrowed to ("" = every show). It lives only in the address, so a list is never
 *  filtered by a choice made earlier on another page. */
export function useShow(): [string, (id: string) => void] {
  const [show, setShowState] = useState("");

  useEffect(() => {
    const sync = () => setShowState(fromUrl() ?? "");
    sync();
    window.addEventListener(EVENT, sync);
    return () => window.removeEventListener(EVENT, sync);
  }, []);

  return [show, chooseShow];
}

/** Adds the chosen show to an API path (`/api/scripts` -> `/api/scripts?series_id=…`). */
export function withShow(path: string, show: string): string {
  if (!show) return path;
  return `${path}${path.includes("?") ? "&" : "?"}series_id=${encodeURIComponent(show)}`;
}

export function ShowFilter({ className = "" }: { className?: string }) {
  const [show, setShow] = useShow();
  const [shows, setShows] = useState<SeriesRow[]>([]);

  useEffect(() => {
    api<{ series: SeriesRow[] }>("/api/series")
      .then((data) => setShows(data.series.filter((row) => row.status !== "archived")))
      .catch(() => {});
  }, []);

  if (shows.length === 0) return null;
  return (
    <label className={`inline-flex items-center gap-2 text-xs text-muted ${className}`}>
      Show
      <select
        className="rounded-full border border-line bg-card px-3 py-1.5 text-sm text-ink"
        value={show}
        onChange={(event) => setShow(event.target.value)}
        aria-label="Filter by show"
      >
        <option value="">All shows</option>
        {shows.map((row) => (
          <option key={row.id} value={row.id}>
            {row.name}
          </option>
        ))}
      </select>
    </label>
  );
}

/** The show a row belongs to, as a small tag that opens that show. A button, because rows are links themselves. */
export function ShowChip({ show }: { show: ShowRef }) {
  const router = useRouter();
  if (!show) return null;
  return (
    <button
      type="button"
      onClick={(event) => {
        event.preventDefault();
        event.stopPropagation();
        router.push(`/shows/${show.id}`);
      }}
      title={`Open ${show.name}`}
      className="rounded-full border border-line bg-black/[0.03] px-2 py-0.5 text-[11px] text-muted hover:border-ink/40 hover:text-ink"
    >
      {show.name}
    </button>
  );
}
