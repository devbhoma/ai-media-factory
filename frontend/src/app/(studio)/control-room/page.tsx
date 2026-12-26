"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { useConfirm } from "@/components/ConfirmDialog";
import { ProductionTab } from "@/components/control/ProductionTab";
import { ScheduleTab } from "@/components/control/ScheduleTab";
import { SystemTab } from "@/components/control/SystemTab";
import { TaskPanel } from "@/components/control/TaskPanel";
import { TasksTab, TaskFilter } from "@/components/control/TasksTab";
import { Banner, GhostButton, PageHeader, PrimaryButton, useIsAdmin } from "@/components/Shell";
import { actOnTask, getOverview, Overview, setPaused, TaskAction, WorkTask } from "@/lib/controlRoom";
import { useConnectionStatus, useRealtimeEvent, useRealtimeReconnect } from "@/lib/realtime";

const TABS = [
  { id: "schedule", label: "Schedule" },
  { id: "production", label: "Production" },
  { id: "tasks", label: "Tasks" },
  { id: "system", label: "System" },
] as const;
type TabId = (typeof TABS)[number]["id"];

/** One page for schedules, production and background work. Each tab answers one question. */
export default function ControlRoomPage() {
  const admin = useIsAdmin();
  const { status: connection } = useConnectionStatus();
  const live = connection === "connected";
  const [tab, setTab] = useState<TabId>("tasks");
  const [filter, setFilter] = useState<TaskFilter>("running");
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [version, setVersion] = useState(0); // raised when a worker or a periodic job changed
  const [confirm, confirmDialog] = useConfirm();
  const soon = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const load = useCallback(async () => {
    try {
      setData(await getOverview());
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the control room");
    }
  }, []);

  // Several events often come together: one refresh answers them all.
  const loadSoon = useCallback(() => {
    clearTimeout(soon.current);
    soon.current = setTimeout(load, 250);
  }, [load]);

  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get("tab");
    if (TABS.some((item) => item.id === wanted)) setTab(wanted as TabId);
  }, []);
  useEffect(() => {
    if (!admin) return;
    load();
    // The live connection brings changes at once; without it, ask every 10 seconds.
    const timer = setInterval(load, live ? 30_000 : 10_000);
    return () => {
      clearInterval(timer);
      clearTimeout(soon.current);
    };
  }, [admin, live, load]);
  useRealtimeReconnect(load);
  useRealtimeEvent("work.changed", ({ payload }) => {
    const known = data?.tasks.find((task) => task.id === payload.id);
    if (known && known.status === payload.status && known.request === (payload.request ?? null)) {
      setData((current) => current && {
        ...current,
        tasks: current.tasks.map((task) => (task.id === payload.id ? { ...task, silent: false, progress: payload.progress || {} } : task)),
      });
      return;
    }
    if (!payload.id) setVersion((n) => n + 1);
    loadSoon();
  });

  const show = (id: TabId) => {
    setTab(id);
    setNotice("");
    window.history.replaceState(null, "", `/control-room?tab=${id}`);
  };

  const act = async (task: WorkTask, action: TaskAction) => {
    const name = `${task.label} "${task.title}"`;
    if (action === "stop" && !(await confirm({ title: "Stop this work?", message: `${name} ends at its next safe point and is not continued. Finished pictures and voices are kept.`, confirmLabel: "Stop", tone: "danger" }))) return;
    if (action === "restart" && task.status === "running" && !(await confirm({ title: "Start again from the beginning?", message: `${name} ends at its next safe point and starts again.`, confirmLabel: "Restart" }))) return;
    if (action === "delete" && !(await confirm({
      title: "Remove from the list?",
      message: task.status === "waiting" || task.status === "paused"
        ? `${name} will not be done. Your story, script and any finished video stay.`
        : "Only this entry goes away. Your story, script and any finished video stay.",
      confirmLabel: "Remove", tone: "danger",
    }))) return;
    setBusy(`${task.id}:${action}`);
    setNotice("");
    try {
      await actOnTask(task.id, action);
      if (action === "delete" && open === task.id) setOpen(null);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "That did not work");
    } finally {
      setBusy(null);
      await load();
    }
  };

  const togglePause = async () => {
    if (!data) return;
    if (!data.paused && !(await confirm({
      title: "Pause everything?",
      message: "Nothing new starts, and running work pauses at its next safe point. An upload that is running is finished first. Videos already booked on YouTube still go public at their time.",
      confirmLabel: "Pause all",
    }))) return;
    setBusy("all");
    try {
      await setPaused(!data.paused);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "That did not work");
    } finally {
      setBusy(null);
      await load();
    }
  };

  if (!admin) {
    return (
      <>
        <PageHeader kicker="Control room" title="For the administrator" subtitle="Only the administrator can open this page." />
        <Link className="underline" href="/">Go to Home</Link>
      </>
    );
  }

  const counts = data?.counts;
  const goTo = (next: TaskFilter) => {
    setFilter(next);
    show("tasks");
  };
  return (
    <div>
      <PageHeader
        kicker="Administrator"
        title="Control room"
        subtitle="Schedules, production and everything that runs in the background."
        action={
          <>
            <span role="status" className="inline-flex items-center gap-2 text-sm text-muted">
              <span aria-hidden className={`h-2 w-2 rounded-full ${live ? "bg-good" : "animate-pulse bg-warn"}`} />
              {live ? "Live" : "Reconnecting"}
            </span>
            {data?.paused
              ? <PrimaryButton type="button" disabled={busy === "all"} onClick={togglePause}>Resume all</PrimaryButton>
              : <GhostButton type="button" disabled={!data || busy === "all"} onClick={togglePause}>Pause all</GhostButton>}
          </>
        }
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {notice ? <Banner tone="warn">{notice}</Banner> : null}
      {data?.paused ? <Banner>Everything is paused. Nothing new starts until you press Resume all. Booked YouTube videos still go public.</Banner> : null}
      {data?.mode === "celery" ? <Banner>This installation runs its work with Celery, so tasks and buttons are not available here.</Banner> : null}

      <div className="desk-card mb-5 grid grid-cols-2 divide-line sm:grid-cols-4 sm:divide-x">
        <Count label="Running now" value={counts?.running} hint={data?.tasks.find((task) => task.status === "running")?.title} onClick={() => goTo("running")} />
        <Count label="Waiting" value={counts?.waiting} hint={counts?.paused ? `${counts.paused} paused` : undefined} onClick={() => goTo(!counts?.waiting && counts?.paused ? "paused" : "waiting")} />
        <Count label="Needs you" value={counts?.needs_you} hint="Open Inbox" href="/inbox" />
        <Count label="Failed" value={counts?.failed} bad onClick={() => goTo("failed")} />
      </div>

      <div role="tablist" aria-label="Control room" className="-mx-1 mb-4 flex gap-1 overflow-x-auto px-1">
        {TABS.map((item) => (
          <button key={item.id} type="button" role="tab" id={`tab-${item.id}`} aria-selected={tab === item.id} aria-controls="control-room-tab" onClick={() => show(item.id)}
            className={`shrink-0 rounded-full border px-3 py-1.5 text-sm ${tab === item.id ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted hover:border-ink/40"}`}>
            {item.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id="control-room-tab" aria-labelledby={`tab-${tab}`}>
        {tab === "schedule" ? <ScheduleTab /> : null}
        {tab === "production" ? <ProductionTab stamp={data?.at} /> : null}
        {tab === "tasks" ? <TasksTab data={data} filter={filter} setFilter={setFilter} onOpen={setOpen} act={act} busy={busy} /> : null}
        {tab === "system" ? <SystemTab version={version} confirm={confirm} onChange={load} /> : null}
      </div>

      {open ? <TaskPanel id={open} row={data?.tasks.find((task) => task.id === open)} onClose={() => setOpen(null)} act={act} busy={busy} /> : null}
      {confirmDialog}
    </div>
  );
}

function Count({ label, value, hint, bad, href, onClick }: { label: string; value?: number; hint?: string; bad?: boolean; href?: string; onClick?: () => void }) {
  const body = (
    <>
      <span className="block text-xs text-muted">{label}</span>
      <span className={`block font-display text-3xl leading-tight ${bad && value ? "text-bad" : ""}`}>{value ?? "–"}</span>
      <span className="block h-4 truncate text-xs text-muted">{hint || ""}</span>
    </>
  );
  const style = "min-w-0 px-4 py-3 text-left hover:bg-black/[0.03]";
  return href ? <Link href={href} className={style}>{body}</Link> : <button type="button" onClick={onClick} className={style}>{body}</button>;
}
