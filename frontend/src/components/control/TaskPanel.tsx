"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Act, TaskButtons } from "@/components/control/TaskButtons";
import { Progress, whenText } from "@/components/control/TasksTab";
import { getTask, TaskDetail, WorkTask } from "@/lib/controlRoom";
import { formatIST, plainError } from "@/lib/labels";

const STATUS: Record<string, string> = { waiting: "Waiting", running: "Running", paused: "Paused", done: "Done", failed: "Failed", stopped: "Stopped" };

/** Everything about one task, beside the list. */
export function TaskPanel({ id, row, onClose, act, busy }: { id: string; row?: WorkTask; onClose: () => void; act: Act; busy: string | null }) {
  const [detail, setDetail] = useState<TaskDetail | null>(null);
  const [gone, setGone] = useState(false);
  const closeButton = useRef<HTMLButtonElement | null>(null);
  const latest = `${row?.status}:${row?.request}:${row?.progress.label}:${row?.updated_at}`;

  useEffect(() => {
    let current = true;
    getTask(id).then((next) => current && setDetail(next)).catch(() => current && setGone(true));
    return () => { current = false; };
  }, [id, latest]);
  useEffect(() => {
    closeButton.current?.focus();
  }, [id]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !document.querySelector('[role="alertdialog"]')) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const task = row || detail;
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-ink/30" role="presentation" onClick={onClose}>
      <aside role="dialog" aria-modal="true" aria-label={task?.title || "Task"} onClick={(event) => event.stopPropagation()}
        className="h-full w-full max-w-md overflow-y-auto bg-card p-5 shadow-desk">
        <div className="flex items-start justify-between gap-3">
          <p className="text-xs text-muted">{task ? [task.label, task.show?.name].filter(Boolean).join(" · ") : ""}</p>
          <button ref={closeButton} type="button" aria-label="Close" onClick={onClose} className="-mt-1 px-2 text-2xl leading-none text-muted hover:text-ink">×</button>
        </div>
        {gone && !task ? <p className="mt-4 text-sm">This task is no longer in the list.</p> : null}
        {!task && !gone ? <p role="status" className="mt-4 text-muted">Loading…</p> : null}
        {task ? (
          <div className="space-y-5">
            <div>
              <h2 className="font-display text-2xl leading-snug">{task.title}</h2>
              <p className="mt-1 text-sm text-muted">{[STATUS[task.status], task.status === "paused" ? "" : whenText(task)].filter(Boolean).join(" · ")}{task.attempt > 1 ? ` · try ${task.attempt}` : ""}</p>
              {task.status === "running" ? <Progress task={task} /> : null}
            </div>
            {task.silent ? <p className="rounded-xl bg-[#fff1f2] p-3 text-sm text-bad">The worker has not answered for a minute. If the Mac just woke up, wait a moment; else restart the worker under System.</p> : null}
            {task.error ? <p className="rounded-xl bg-[#fff1f2] p-3 text-sm text-bad">{plainError(task.error)}</p> : null}
            <div className="flex flex-wrap items-center gap-3">
              <TaskButtons task={task} act={act} busy={busy} />
              {task.link ? <Link href={task.link} className="text-sm underline">Open its page</Link> : null}
            </div>
            {detail ? (
              <div>
                <h3 className="mb-2 text-sm font-semibold">What happened</h3>
                <ol className="space-y-2 border-l border-line pl-4">
                  {detail.history.map((step, index) => (
                    <li key={`${step.at}-${index}`} className="text-sm">
                      <span className="block text-xs text-muted">{formatIST(step.at, false)}</span>
                      {plainError(step.text)}
                    </li>
                  ))}
                </ol>
              </div>
            ) : null}
            {detail?.log ? (
              <details>
                <summary className="cursor-pointer text-sm underline">Details for a developer</summary>
                <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-xl bg-ink p-3 text-xs text-paper">{detail.log}</pre>
              </details>
            ) : null}
          </div>
        ) : null}
      </aside>
    </div>
  );
}
