"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

export type ShowRef = { id: string; name: string } | null | undefined;
type SeriesRow = { id: string; name: string; status: string };

const KEY = "studio.show";
const EVENT = "studio-show-change";

function fromUrl(): string | null {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get("show");
}

/** Remember a show choice, put it in the address and tell every list. "" means all shows. */
export function chooseShow(id: string) {
  window.localStorage.setItem(KEY, id);
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("show", id);
  else url.searchParams.delete("show");
  window.history.replaceState(null, "", url.toString());
  window.dispatchEvent(new Event(EVENT));
}

/** The show the lists are narrowed to ("" = every show). A `?show=` link wins; the choice is remembered across pages. */
export function useShow(): [string, (id: string) => void] {
  const [show, setShowState] = useState("");

  useEffect(() => {
    const linked = fromUrl();
    if (linked !== null) window.localStorage.setItem(KEY, linked);
    setShowState(linked ?? window.localStorage.getItem(KEY) ?? "");
    const sync = () => setShowState(window.localStorage.getItem(KEY) ?? "");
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

/** The show a row belongs to, as a small clickable tag that narrows every list to that show. */
export function ShowChip({ show }: { show: ShowRef }) {
  if (!show) return null;
  return (
    <button
      type="button"
      onClick={(event) => {
        event.preventDefault();
        event.stopPropagation();
        chooseShow(show.id);
      }}
      title={`Show only ${show.name}`}
      className="rounded-full border border-line bg-black/[0.03] px-2 py-0.5 text-[11px] text-muted hover:border-ink/40 hover:text-ink"
    >
      {show.name}
    </button>
  );
}
