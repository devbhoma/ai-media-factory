"use client";

import Link from "next/link";
import { StatusBadge } from "@/components/Shell";
import { Inbox, OpsStatus } from "@/lib/api";
import { formatIST, privacyLabel, publishStatusLabel, relativeTime } from "@/lib/labels";

const hour = (h: number) => `${String(h).padStart(2, "0")}:15 IST`;

/** The machinery at a glance: autopilot, slots, uploads, workers and cost. */
export function StatusStrip({ inbox, ops, monthCost }: { inbox: Inbox | null; ops: OpsStatus | null; monthCost: number | null }) {
  const autopilot = inbox?.autopilot;
  const workersOk = ops?.workers.ok;
  const deadQueues = ops ? Object.entries(ops.workers.queues || {}).filter(([, q]) => !q.alive).map(([name]) => name) : [];

  const tiles: Array<{ label: string; value: string; hint?: string; tone?: "good" | "bad" | "warn"; href?: string }> = [
    {
      label: "Autopilot",
      value: autopilot ? (autopilot.enabled ? "On" : "Off") : "–",
      hint: autopilot?.enabled ? `Daily ${hour(autopilot.run_hour_ist)}` : "Nothing runs on its own",
      tone: autopilot?.enabled ? "good" : "warn",
      href: "/automation",
    },
    {
      label: "Auto-publish",
      value: autopilot ? (autopilot.auto_publish ? "On" : "Off") : "–",
      hint: autopilot?.auto_publish ? privacyLabel(autopilot.publish_privacy) : "Videos wait for you",
      href: "/automation",
    },
    {
      label: "Next free slot",
      value: autopilot?.next_slot ? formatIST(autopilot.next_slot, false) : "–",
      hint: autopilot?.next_slot ? relativeTime(autopilot.next_slot) : autopilot?.publish_slots_ist.join(", "),
      href: "/calendar",
    },
    {
      label: "YouTube uploads left",
      value: ops ? String(ops.youtube_quota.uploads_left) : "–",
      hint: ops ? `today · resets ${relativeTime(ops.youtube_quota.resets_at)}` : undefined,
      tone: ops && ops.youtube_quota.uploads_left === 0 ? "bad" : undefined,
    },
    {
      label: "Workers",
      value: ops ? (ops.workers.inline ? "In the app" : workersOk ? "Running" : "Down") : "–",
      hint: ops
        ? ops.workers.inline
          ? "Jobs and the daily schedule run inside the app"
          : deadQueues.length ? `Not responding: ${deadQueues.join(", ")}` : ops.workers.error || "All queues alive"
        : undefined,
      tone: ops ? (workersOk ? "good" : "bad") : undefined,
    },
    {
      label: "Spend this month",
      value: monthCost != null ? `$${monthCost.toFixed(2)}` : "–",
      href: "/automation",
    },
  ];

  const toneClass = { good: "text-good", bad: "text-bad", warn: "text-warn" };

  return (
    <div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">
        {tiles.map((tile) => {
          const body = (
            <>
              <p className="text-[10px] uppercase tracking-[0.14em] text-muted">{tile.label}</p>
              <p className={`mt-0.5 font-display text-xl leading-tight ${tile.tone ? toneClass[tile.tone] : ""}`}>{tile.value}</p>
              {tile.hint ? <p className="mt-0.5 truncate text-[11px] text-muted" title={tile.hint}>{tile.hint}</p> : null}
            </>
          );
          return tile.href ? (
            <Link key={tile.label} href={tile.href} className="desk-card block px-3 py-2.5 transition hover:border-ink/40">
              {body}
            </Link>
          ) : (
            <div key={tile.label} className="desk-card px-3 py-2.5">
              {body}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function Upcoming({ inbox }: { inbox: Inbox }) {
  return (
    <section className="desk-card p-5">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-display text-2xl">Coming up</h2>
        <Link className="text-sm underline" href="/calendar">
          Calendar
        </Link>
      </div>
      {inbox.upcoming.length === 0 ? (
        <p className="mt-2 text-sm text-muted">
          Nothing scheduled yet.
          {inbox.autopilot.next_slot ? ` Next free slot: ${formatIST(inbox.autopilot.next_slot)}.` : ""}
        </p>
      ) : (
        <ul className="mt-3 divide-y divide-line">
          {inbox.upcoming.map((row) => (
            <li key={`${row.episode_id}-${row.scheduled_for}`} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
              <Link className="min-w-0 flex-1 truncate hover:underline" href={`/production/${row.episode_id}`}>
                {row.title || "Untitled video"}
              </Link>
              <span className="text-xs text-muted">{formatIST(row.scheduled_for)}</span>
              <StatusBadge tone={row.status === "failed" ? "bad" : row.status === "uploaded" ? "good" : "neutral"}>
                {publishStatusLabel(row.status)}
              </StatusBadge>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-xs text-muted">
        Slots (IST): {inbox.autopilot.publish_slots_ist.join(", ") || "none"} ·{" "}
        <Link className="underline" href="/automation">
          change
        </Link>
      </p>
    </section>
  );
}
