"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Act, TaskButtons } from "@/components/control/TaskButtons";
import { StatusBadge } from "@/components/Shell";
import { howLong, Overview, WorkTask } from "@/lib/controlRoom";
import { formatIST, formatISTTime, plainError } from "@/lib/labels";

export type TaskFilter = "running" | "waiting" | "paused" | "failed" | "done";
const FILTERS: Array<[TaskFilter, string]> = [["running", "Running"], ["waiting", "Waiting"], ["paused", "Paused"], ["failed", "Failed"], ["done", "Done"]];
const EMPTY: Record<TaskFilter, string> = {
  running: "Nothing is running right now.",
  waiting: "Nothing is waiting.",
  paused: "Nothing is paused.",
  failed: "Nothing failed.",
  done: "Nothing finished in the last days.",
};

export function matches(task: WorkTask, filter: TaskFilter) {
  return filter === "failed" ? task.status === "failed" || task.status === "stopped" : task.status === filter;
}

export function TasksTab({ data, filter, setFilter, onOpen, act, busy }: {
  data: Overview | null; filter: TaskFilter; setFilter: (next: TaskFilter) => void; onOpen: (id: string) => void; act: Act; busy: string | null;
}) {
  const [show, setShow] = useState("");
  const [kind, setKind] = useState("");
  const [, tick] = useState(0);
  useEffect(() => { // the minutes on the rows
    const timer = setInterval(() => tick((n) => n + 1), 30_000);
    return () => clearInterval(timer);
  }, []);
  const tasks = useMemo(() => data?.tasks || [], [data]);
  const shows = [...new Map(tasks.filter((task) => task.show?.name).map((task) => [task.show!.id, task.show!.name!])).entries()];
  const kinds = [...new Map(tasks.map((task) => [task.kind, task.label])).entries()];
  const rows = tasks.filter((task) => matches(task, filter) && (!show || task.show?.id === show) && (!kind || task.kind === kind));
  const older = filter === "failed" && !show ? (data?.older || []).filter((row) => !kind || row.kind === kind) : [];
  const count = (id: TaskFilter) => tasks.filter((task) => matches(task, id)).length + (id === "failed" ? data?.older.length || 0 : 0);

  if (!data) return <p role="status" className="text-muted">Loading…</p>;
  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {FILTERS.map(([id, label]) => (
          <button key={id} type="button" aria-pressed={filter === id} onClick={() => setFilter(id)}
            className={`rounded-full border px-3 py-1 text-xs ${filter === id ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted hover:border-ink/40"}`}>
            {label}{id !== "done" && count(id) ? ` ${count(id)}` : ""}
          </button>
        ))}
        <span className="flex gap-2 sm:ml-auto">
          <select aria-label="Show" className="rounded-full border border-line bg-card px-3 py-1 text-xs" value={show} onChange={(event) => setShow(event.target.value)}>
            <option value="">All shows</option>
            {shows.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
          <select aria-label="Type" className="rounded-full border border-line bg-card px-3 py-1 text-xs" value={kind} onChange={(event) => setKind(event.target.value)}>
            <option value="">All types</option>
            {kinds.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </span>
      </div>

      {rows.length || older.length ? (
        <ul className="desk-card divide-y divide-line">
          {rows.map((task) => <TaskRow key={task.id} task={task} onOpen={onOpen} act={act} busy={busy} />)}
          {older.map((row) => (
            <li key={row.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
              <div className="min-w-0 flex-1 basis-60">
                <p className="truncate text-sm font-medium">{row.title}</p>
                <p className="text-xs text-muted">{row.label} · {formatIST(row.updated_at)}</p>
                <p className="mt-0.5 line-clamp-2 text-xs text-bad">{plainError(row.error)}</p>
              </div>
              <Link href={row.link} className="text-xs underline">Open</Link>
            </li>
          ))}
        </ul>
      ) : <p className="desk-card p-6 text-center text-sm text-muted">{EMPTY[filter]}</p>}
    </section>
  );
}

function TaskRow({ task, onOpen, act, busy }: { task: WorkTask; onOpen: (id: string) => void; act: Act; busy: string | null }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 hover:bg-black/[0.02]">
      <button type="button" onClick={() => onOpen(task.id)} className="min-w-0 flex-1 basis-60 text-left">
        <span className="block truncate text-sm font-medium">{task.title}</span>
        <span className="block text-xs text-muted">{[task.label, task.show?.name, whenText(task)].filter(Boolean).join(" · ")}</span>
        {task.error ? <span className="mt-0.5 line-clamp-2 text-xs text-bad">{plainError(task.error)}</span> : null}
        {task.status === "running" ? <Progress task={task} /> : null}
      </button>
      {task.silent ? <StatusBadge tone="bad">not responding</StatusBadge> : task.status === "stopped" ? <StatusBadge>stopped</StatusBadge> : null}
      <TaskButtons task={task} act={act} busy={busy} />
    </li>
  );
}

export function whenText(task: WorkTask): string {
  if (task.status === "running") return howLong(task.started_at);
  if (task.status === "waiting") {
    if (task.not_before && new Date(task.not_before).getTime() > Date.now()) return `tries again at ${formatISTTime(task.not_before)}`;
    return task.place === 1 ? "next in line" : `number ${task.place ?? "?"} in line`;
  }
  if (task.status === "paused") return "paused";
  if (task.status === "done") return `${formatIST(task.finished_at)}, took ${howLong(task.started_at, task.finished_at)}`;
  return formatIST(task.updated_at);
}

export function Progress({ task }: { task: WorkTask }) {
  const { label, percent, detail } = task.progress;
  const known = typeof percent === "number";
  return (
    <span className="mt-1.5 block max-w-md">
      <span className="flex justify-between gap-3 text-xs">
        <span className="truncate">{label || "Starting"}{detail ? `, ${detail}` : ""}</span>
        {known ? <span className="tabular-nums">{percent}%</span> : null}
      </span>
      <span role="progressbar" aria-label={task.title} aria-valuemin={0} aria-valuemax={100} aria-valuenow={known ? percent : undefined} className="mt-1 block h-1.5 overflow-hidden rounded-full bg-black/10">
        <span className={`block h-full rounded-full bg-accent transition-[width] ${known ? "" : "animate-pulse"}`} style={{ width: known ? `${percent}%` : "100%" }} />
      </span>
    </span>
  );
}
