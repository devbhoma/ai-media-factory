"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useConfirm } from "@/components/ConfirmDialog";
import { InboxActions, InboxCard } from "@/components/inbox";
import { Banner, EmptyState, PageHeader, PrimaryButton, useInboxBadge } from "@/components/Shell";
import { getInbox, Inbox, InboxItem, releaseEpisodes } from "@/lib/api";
import { formatIST, privacyLabel } from "@/lib/labels";
import { useRealtimeEvent, useRealtimeReconnect } from "@/lib/realtime";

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

  const scheduleReload = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      load().catch(() => {});
    }, 700);
  }, [load]);

  useEffect(() => {
    load().catch((err) => setError(err instanceof Error ? err.message : "Could not load the inbox"));
    const interval = setInterval(() => {
      load().catch(() => {});
    }, 60_000);
    return () => {
      clearInterval(interval);
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load]);

  useRealtimeEvent(REFRESH_EVENTS, scheduleReload);
  useRealtimeReconnect(() => {
    load().catch(() => {});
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
        subtitle="Everything that waits for your decision, from every show."
        action={
          reviewIds.length > 1 ? (
            <PrimaryButton onClick={releaseAll} disabled={bulkBusy} className="hidden sm:inline-block">
              {bulkBusy ? "Scheduling…" : `Approve & schedule all (${reviewIds.length})`}
            </PrimaryButton>
          ) : null
        }
      />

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

      {reviewIds.length > 1 ? (
        <div className="fixed inset-x-0 bottom-14 z-20 border-t border-line bg-paper/95 p-3 backdrop-blur sm:hidden">
          <PrimaryButton onClick={releaseAll} disabled={bulkBusy} className="w-full py-3 text-base">
            {bulkBusy ? "Scheduling…" : `Approve & schedule all (${reviewIds.length})`}
          </PrimaryButton>
        </div>
      ) : null}

      {confirmDialog}
    </div>
  );
}
