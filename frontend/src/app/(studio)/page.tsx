"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useConfirm } from "@/components/ConfirmDialog";
import { InboxActions, InboxCard } from "@/components/inbox";
import { Banner, EmptyState, PageHeader, PrimaryButton, StatusBadge, useInboxBadge } from "@/components/Shell";
import { api, getInbox, getOpsStatus, Inbox, InboxItem, OpsStatus, releaseEpisodes } from "@/lib/api";
import { formatIST, privacyLabel, publishStatusLabel, relativeTime } from "@/lib/labels";
import { useRealtimeEvent, useRealtimeReconnect } from "@/lib/realtime";

type Overview = { month_cost_usd: number };

const REFRESH_EVENTS = [
  "render.completed",
  "render.failed",
  "episode.state_changed",
  "publish.completed",
  "publish.failed",
  "script_draft.completed",
  "script_draft.failed",
  "script.status_changed",
  "story.changed",
  "story_run.completed",
  "automation.completed",
  "automation.failed",
  "research.completed",
] as const;

const GROUPS: Array<{ key: string; title: string; severities: InboxItem["severity"][] }> = [
  { key: "problems", title: "Problems", severities: ["error", "warning"] },
  { key: "decide", title: "Needs your decision", severities: ["action"] },
  { key: "fyi", title: "When you have a minute", severities: ["info"] },
];

function hour(h: number) {
  return `${String(h).padStart(2, "0")}:15 IST`;
}

export default function InboxPage() {
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [ops, setOps] = useState<OpsStatus | null>(null);
  const [monthCost, setMonthCost] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState<Array<{ id: number; tone: "good" | "bad"; text: string }>>([]);
  const [busyIds, setBusyIds] = useState<string[]>([]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [confirm, confirmDialog] = useConfirm();
  const { setCount } = useInboxBadge();
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async () => {
    const next = await getInbox();
    setInbox(next);
    setCount(next.counts.needs_me);
    setError("");
    return next;
  }, [setCount]);

  const loadStatus = useCallback(() => {
    getOpsStatus().then(setOps).catch(() => setOps(null));
    api<Overview>("/api/overview")
      .then((row) => setMonthCost(row.month_cost_usd))
      .catch(() => {});
  }, []);

  const scheduleReload = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      load().catch(() => {});
    }, 700);
  }, [load]);

  useEffect(() => {
    load().catch((err) => setError(err instanceof Error ? err.message : "Could not load the inbox"));
    loadStatus();
    const interval = setInterval(() => {
      load().catch(() => {});
      loadStatus();
    }, 60_000);
    return () => {
      clearInterval(interval);
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load, loadStatus]);

  useRealtimeEvent(REFRESH_EVENTS, scheduleReload);
  useRealtimeReconnect(() => {
    load().catch(() => {});
    loadStatus();
  });

  const pushFlash = useCallback((tone: "good" | "bad", text: string) => {
    const id = Date.now() + Math.random();
    setFlash((current) => [...current.slice(-2), { id, tone, text }]);
    setTimeout(() => setFlash((current) => current.filter((row) => row.id !== id)), 9000);
  }, []);

  const actions: InboxActions = useMemo(
    () => ({
      confirm,
      busy: (itemId: string) => busyIds.includes(itemId) || bulkBusy,
      nextSlot: inbox?.autopilot.next_slot ?? null,
      defaultPrivacy: inbox?.autopilot.publish_privacy ?? "scheduled",
      run: async (item, label, task) => {
        setBusyIds((current) => [...current, item.id]);
        try {
          const message = await task();
          if (message) pushFlash("good", message);
          await load().catch(() => {});
        } catch (err) {
          pushFlash("bad", `${label}: ${err instanceof Error ? err.message : "failed"}`);
          await load().catch(() => {});
        } finally {
          setBusyIds((current) => current.filter((id) => id !== item.id));
        }
      },
    }),
    [confirm, busyIds, bulkBusy, inbox?.autopilot.next_slot, inbox?.autopilot.publish_privacy, load, pushFlash],
  );

  const reviewIds = useMemo(
    () => (inbox?.items || []).filter((item) => item.type === "review_video").map((item) => item.entity_id).filter(Boolean) as string[],
    [inbox],
  );

  async function releaseAll() {
    if (!reviewIds.length) return;
    const ok = await confirm({
      title: `Approve & schedule ${reviewIds.length} video${reviewIds.length === 1 ? "" : "s"}?`,
      message: `Each video takes the next free publish slot (${privacyLabel(inbox?.autopilot.publish_privacy).toLowerCase()}).`,
      confirmLabel: "Approve & schedule all",
    });
    if (!ok) return;
    setBulkBusy(true);
    try {
      const { results } = await releaseEpisodes(reviewIds);
      const done = results.filter((row) => row.ok);
      const failed = results.filter((row) => !row.ok);
      if (done.length) {
        const slots = done.map((row) => formatIST(row.scheduled_for)).filter(Boolean);
        pushFlash("good", `${done.length} video${done.length === 1 ? "" : "s"} scheduled${slots.length ? `: ${slots.join(" · ")}` : "."}`);
      }
      if (failed.length) pushFlash("bad", `${failed.length} could not be scheduled: ${Array.from(new Set(failed.map((row) => row.error))).join(" ")}`);
      await load();
    } catch (err) {
      pushFlash("bad", err instanceof Error ? err.message : "Bulk release failed");
    } finally {
      setBulkBusy(false);
    }
  }

  const items = inbox?.items || [];
  const nothing = inbox !== null && items.length === 0;

  return (
    <div>
      <PageHeader
        kicker="Inbox"
        title={nothing ? "Nothing needs you" : "What needs you"}
        subtitle="Autopilot researches, writes and renders. Anything it can't finish on its own lands here."
        action={
          reviewIds.length > 1 ? (
            <PrimaryButton onClick={releaseAll} disabled={bulkBusy} className="hidden sm:inline-block">
              {bulkBusy ? "Scheduling…" : `Approve & schedule all (${reviewIds.length})`}
            </PrimaryButton>
          ) : null
        }
      />

      <StatusStrip inbox={inbox} ops={ops} monthCost={monthCost} />

      {error ? <Banner tone="bad">{error}</Banner> : null}
      {flash.map((row) => (
        <Banner key={row.id} tone={row.tone}>
          <span role="status">{row.text}</span>
        </Banner>
      ))}

      {inbox === null && !error ? <p role="status" className="text-muted">Loading the inbox…</p> : null}

      {nothing ? (
        <EmptyState
          title="Nothing needs you"
          description={
            inbox?.autopilot.enabled
              ? `Autopilot runs daily at ${hour(inbox.autopilot.run_hour_ist)}. Finished videos will show up here${inbox.autopilot.auto_publish ? " only if they need a look" : " for Approve & schedule"}.`
              : "Autopilot is off. Switch it on to research, write and render videos for you every day."
          }
          action={
            !inbox?.autopilot.enabled ? (
              <Link className="rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white" href="/automation">
                Set up Autopilot
              </Link>
            ) : undefined
          }
        />
      ) : null}

      {GROUPS.map((group) => {
        const rows = items.filter((item) => group.severities.includes(item.severity));
        if (!rows.length) return null;
        return (
          <section key={group.key} className="mb-6">
            <h2 className="mb-2 flex items-center gap-2 font-display text-2xl">
              {group.title}
              <span className="rounded-full bg-black/5 px-2 py-0.5 font-sans text-xs text-muted">{rows.length}</span>
            </h2>
            <div className="space-y-3">
              {rows.map((item) => (
                <InboxCard key={item.id} item={item} actions={actions} />
              ))}
            </div>
          </section>
        );
      })}

      {inbox ? <Upcoming inbox={inbox} /> : null}

      {reviewIds.length > 1 ? (
        <div className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-paper/95 p-3 backdrop-blur sm:hidden">
          <PrimaryButton onClick={releaseAll} disabled={bulkBusy} className="w-full py-3 text-base">
            {bulkBusy ? "Scheduling…" : `Approve & schedule all (${reviewIds.length})`}
          </PrimaryButton>
        </div>
      ) : null}

      {confirmDialog}
    </div>
  );
}

function StatusStrip({ inbox, ops, monthCost }: { inbox: Inbox | null; ops: OpsStatus | null; monthCost: number | null }) {
  const autopilot = inbox?.autopilot;
  const counts = inbox?.counts;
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
    <div className="mb-5">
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
      {counts ? (
        <div className="mt-2 flex flex-wrap gap-1.5 text-xs">
          <CountLink href="/production?state=qc_passed" label="ready for review" value={counts.review_video} />
          <CountLink href="/production?state=qc_failed" label="failures" value={counts.failures} tone="bad" />
          <CountLink href="/stories?status=draft" label="stories to review" value={counts.draft_stories} />
          <CountLink href="/topics?status=new" label="new topics" value={counts.new_topics} />
        </div>
      ) : null}
    </div>
  );
}

function CountLink({ href, label, value, tone }: { href: string; label: string; value: number; tone?: "bad" }) {
  return (
    <Link
      href={href}
      className={`rounded-full border px-3 py-1 transition hover:border-ink/40 ${
        tone === "bad" && value ? "border-bad/30 bg-[#fff1f2] text-bad" : "border-line bg-card text-muted"
      }`}
    >
      <span className="font-semibold text-ink">{value}</span> {label}
    </Link>
  );
}

function Upcoming({ inbox }: { inbox: Inbox }) {
  return (
    <section className="desk-card mt-6 p-5">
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
