"use client";

import type { TaskAction, WorkTask } from "@/lib/controlRoom";

const NAMES: Record<TaskAction, string> = {
  pause: "Pause", resume: "Resume", stop: "Stop", restart: "Restart", retry: "Retry", first: "Do first", now: "Retry now", delete: "Remove",
};
const ASKED: Record<string, string> = { pause: "Pausing at the next safe point…", stop: "Stopping at the next safe point…", restart: "Restarting at the next safe point…" };

export type Act = (task: WorkTask, action: TaskAction) => void;

/** Only the buttons that make sense now; the server decides which. */
export function TaskButtons({ task, act, busy }: { task: WorkTask; act: Act; busy: string | null }) {
  if (task.request) return <span className="text-xs text-muted">{ASKED[task.request] || "Ending…"}</span>;
  if (task.status === "running" && !task.interruptible) return <span className="text-xs text-muted">An upload can't be paused</span>;
  return (
    <span className="flex flex-wrap gap-1.5">
      {task.actions.map((action) => (
        <button key={action} type="button" disabled={busy !== null} aria-label={`${NAMES[action]}: ${task.title}`}
          onClick={(event) => {
            event.stopPropagation();
            act(task, action);
          }}
          className={`rounded-full border px-3 py-1 text-xs transition disabled:opacity-50 ${action === "retry" || action === "resume" || action === "now" ? "border-accent bg-accent text-white hover:opacity-90" : action === "delete" || action === "stop" ? "border-line text-bad hover:border-bad" : "border-line bg-card hover:border-ink/40"}`}>
          {busy === `${task.id}:${action}` ? "…" : NAMES[action]}
        </button>
      ))}
    </span>
  );
}
