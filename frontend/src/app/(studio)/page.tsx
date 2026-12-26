"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { StatusStrip, Upcoming } from "@/components/HomeStatus";
import { ShowCard } from "@/components/ShowCard";
import { Banner, PageHeader, useIsAdmin } from "@/components/Shell";
import { api, getInbox, getOpsStatus, getShows, Inbox, OpsStatus, ShowSummary } from "@/lib/api";
import { plainError } from "@/lib/labels";
import { useRealtimeEvent, useRealtimeReconnect } from "@/lib/realtime";

const FIRST = 4;

/** Home answers three questions: what needs me, how are my shows, what goes out next. */
export default function HomePage() {
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [shows, setShows] = useState<ShowSummary[] | null>(null);
  const [ops, setOps] = useState<OpsStatus | null>(null);
  const [cost, setCost] = useState<number | null>(null);
  const [error, setError] = useState("");
  const admin = useIsAdmin();

  const load = useCallback(async () => {
    try {
      const [box, rows] = await Promise.all([getInbox(), getShows()]);
      setInbox(box);
      setShows(rows);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the studio");
    }
  }, []);
  useEffect(() => {
    load();
    getOpsStatus().then(setOps).catch(() => setOps(null));
    api<{ month_cost_usd: number }>("/api/overview").then((row) => setCost(row.month_cost_usd)).catch(() => {});
    const timer = setInterval(load, 60_000);
    return () => clearInterval(timer);
  }, [load]);
  useRealtimeEvent(["render.completed", "render.failed", "episode.state_changed", "publish.completed", "publish.failed",
    "script_draft.completed", "story_run.completed"] as const, () => load());
  useRealtimeReconnect(() => load());

  const items = inbox?.items || [];
  const running = (shows || []).filter((row) => row.status === "active" && row.id !== "other");

  return (
    <div className="space-y-8">
      <PageHeader kicker="Home" title={inbox ? (inbox.counts.needs_me ? `${inbox.counts.needs_me} thing${inbox.counts.needs_me === 1 ? "" : "s"} need${inbox.counts.needs_me === 1 ? "s" : ""} you` : "All caught up") : "Your studio"} />
      {error ? <Banner tone="bad">{error}</Banner> : null}

      {items.length ? (
        <section>
          <SectionHead title="Needs you" href="/inbox" link={items.length > FIRST ? "See all in Inbox" : "Open Inbox"} />
          <ul className="desk-card divide-y divide-line">
            {items.slice(0, FIRST).map((item) => (
              <li key={item.id}>
                <Link href={item.link || "/inbox"} className="flex items-center gap-3 px-4 py-3 hover:bg-black/[0.03]">
                  <span aria-hidden className={`h-2 w-2 shrink-0 rounded-full ${item.severity === "error" ? "bg-bad" : item.severity === "warning" ? "bg-warn" : "bg-accent"}`} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{item.title}</span>
                    <span className="block truncate text-xs text-muted">{plainError(item.detail)}</span>
                  </span>
                  <span className="shrink-0 text-xs text-muted">Open ›</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section>
        <SectionHead title="Your shows" href="/shows" link="All shows" />
        {shows === null && !error ? <p role="status" className="text-muted">Loading…</p> : null}
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">{running.map((show) => <ShowCard key={show.id} show={show} />)}</div>
      </section>

      {inbox ? <Upcoming inbox={inbox} /> : null}

      <section>
        <SectionHead title="System" href={admin ? "/control-room" : "/settings"} link={admin ? "Control room" : "Settings"} />
        <StatusStrip inbox={inbox} ops={ops} monthCost={cost} />
      </section>
    </div>
  );
}

function SectionHead({ title, href, link }: { title: string; href: string; link: string }) {
  return (
    <div className="mb-2 flex items-baseline justify-between gap-2">
      <h2 className="font-display text-2xl">{title}</h2>
      <Link className="text-sm underline" href={href}>{link}</Link>
    </div>
  );
}
