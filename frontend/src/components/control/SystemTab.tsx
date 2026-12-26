"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { ConfirmOptions } from "@/components/ConfirmDialog";
import { Banner, StatusBadge } from "@/components/Shell";
import { actOnJob, actOnWorker, getSystem, PeriodicJob, SystemInfo, Worker, WorkerAction } from "@/lib/controlRoom";
import { formatIST, plainError } from "@/lib/labels";

const WORKER_STATUS: Record<Worker["status"], [string, "good" | "warn" | "bad" | "neutral"]> = {
  working: ["working", "good"], idle: ["ready", "good"], stopping: ["stopping at a safe point", "warn"], stopped: ["stopped", "neutral"],
  starting: ["starting", "warn"], silent: ["not responding", "bad"], off: ["not running", "bad"],
};
const WORKER_BUTTON: Record<WorkerAction, string> = { start: "Start", stop: "Stop", restart: "Restart", force: "Force restart" };
const JOB_STATUS: Record<string, string> = { ok: "fine", failed: "failed", running: "running", waiting: "waiting", idle: "–", never: "not run yet" };
const small = "rounded-full border border-line bg-card px-3 py-1 text-xs hover:border-ink/40 disabled:opacity-50";

export function SystemTab({ version, confirm, onChange }: { version: number; confirm: (options: ConfirmOptions) => Promise<boolean>; onChange: () => void }) {
  const [info, setInfo] = useState<SystemInfo | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => getSystem().then((next) => {
    setInfo(next);
    setError("");
  }).catch((err: Error) => setError(err.message)), []);
  useEffect(() => {
    load();
    const timer = setInterval(load, 10_000);
    return () => clearInterval(timer);
  }, [load, version]);

  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await work();
      await load();
      onChange();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work");
    } finally {
      setBusy(false);
    }
  };
  const worker = async (row: Worker, action: WorkerAction) => {
    const ask: Partial<Record<WorkerAction, ConfirmOptions>> = {
      stop: { title: `Stop the ${row.label.toLowerCase()}?`, message: "It finishes to a safe point. Its work waits until you start it again.", confirmLabel: "Stop", tone: "danger" },
      force: { title: "Force a restart?", message: "The step it is in now is thrown away and done again. Finished steps are kept.", confirmLabel: "Force restart", tone: "danger" },
    };
    const question = ask[action];
    if (question && !(await confirm(question))) return;
    run(() => actOnWorker(row.name, action));
  };
  const job = async (row: PeriodicJob, action: "run" | "pause" | "resume") => {
    if (action === "pause" && row.warning && !(await confirm({ title: `Pause "${row.label}"?`, message: row.warning, confirmLabel: "Pause it", tone: "danger" }))) return;
    run(() => actOnJob(row.name, action));
  };

  if (!info) return error ? <Banner tone="bad">{error}</Banner> : <p role="status" className="text-muted">Loading…</p>;
  const { youtube, ai, storage } = info;
  return (
    <div className="space-y-8">
      {error ? <Banner tone="bad">{error}</Banner> : null}
      <section>
        <h2 className="mb-2 font-display text-2xl">Workers</h2>
        {info.workers.separate ? null : (
          <Banner>
            The work runs inside the web server now, so it is interrupted when that restarts (it goes on by itself afterwards).
            To run it separately, open a terminal in the project folder and type <code className="font-semibold">make worker</code>.
          </Banner>
        )}
        <ul className="desk-card divide-y divide-line">
          {info.workers.rows.map((row) => {
            const [text, tone] = WORKER_STATUS[row.status];
            return (
              <li key={row.name} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
                <div className="min-w-0 flex-1 basis-52">
                  <p className="text-sm font-medium">{row.label}</p>
                  <p className="text-xs text-muted">{row.does}{row.started_at && row.status !== "off" ? ` · since ${formatIST(row.started_at, false)}` : ""}</p>
                  {row.old_code && info.workers.separate ? <p className="mt-0.5 text-xs text-warn">The app was updated after this worker started. Press Restart to use the new version.</p> : null}
                </div>
                <StatusBadge tone={tone}>{text}</StatusBadge>
                <span className="flex gap-1.5">
                  {row.actions.map((action) => <button key={action} type="button" disabled={busy} className={small} onClick={() => worker(row, action)}>{WORKER_BUTTON[action]}</button>)}
                </span>
              </li>
            );
          })}
        </ul>
      </section>

      <section>
        <h2 className="mb-2 font-display text-2xl">Health</h2>
        <dl className="desk-card divide-y divide-line text-sm">
          <Health name="Local AI" ok={ai.running && ai.installed} text={!ai.enabled ? "Switched off" : !ai.running ? "Not running. In the project folder, type: make ollama" : ai.installed ? `Ready (${ai.model})` : `${ai.model} is not installed`} />
          <Health name="Disk" ok={storage.ok} text={storage.message || (storage.free_gb != null ? `${Math.round(storage.free_gb)} GB free` : "Unknown")} />
          {info.memory_gb != null ? <Health name="Memory" ok={info.memory_gb >= 7} text={`${info.memory_gb} GB can be used now${info.memory_gb < 7 ? ". Painting pictures needs about 7 GB: close other apps first" : ""}`} /> : null}
          <Health name="YouTube sign-in" ok={youtube.connected && !youtube.soon}
            text={!youtube.connected ? "Not connected, so nothing can be uploaded" : youtube.ends_at ? `Ends ${formatIST(youtube.ends_at)}` : youtube.known ? "Connected" : "Connected. Google ends it 7 days after you signed in; the date shows here from your next sign-in on"}
            link={!youtube.connected || youtube.soon || !youtube.known ? { href: "/settings", label: youtube.connected ? "Sign in again" : "Sign in" } : undefined} />
        </dl>
      </section>

      <section>
        <h2 className="mb-2 font-display text-2xl">Jobs that run by themselves</h2>
        <ul className="desk-card divide-y divide-line">
          {info.periodic.map((row) => (
            <li key={row.name} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
              <div className="min-w-0 flex-1 basis-52">
                <p className="text-sm font-medium">{row.label}</p>
                <p className="text-xs text-muted">
                  Last: {row.last_run_at ? `${formatIST(row.last_run_at, false)}, ${JOB_STATUS[row.status] || row.status}` : "never"} · {row.paused ? "paused" : `next: ${formatIST(row.next_run_at, false)}`}
                </p>
                {row.status === "failed" && row.error ? <p className="mt-0.5 line-clamp-2 text-xs text-bad">{plainError(row.error)}</p> : null}
              </div>
              {row.paused ? <StatusBadge tone="warn">paused</StatusBadge> : null}
              <span className="flex gap-1.5">
                <button type="button" className={small} disabled={busy || row.status === "running" || row.status === "waiting"} aria-label={`Run now: ${row.label}`} onClick={() => job(row, "run")}>Run now</button>
                <button type="button" className={small} disabled={busy} aria-label={`${row.paused ? "Resume" : "Pause"}: ${row.label}`} onClick={() => job(row, row.paused ? "resume" : "pause")}>{row.paused ? "Resume" : "Pause"}</button>
              </span>
            </li>
          ))}
        </ul>
      </section>

      {info.actions.length ? (
        <section>
          <h2 className="mb-2 font-display text-2xl">Who did what</h2>
          <ul className="desk-card divide-y divide-line text-sm">
            {info.actions.map((row) => (
              <li key={row.id} className="flex flex-wrap gap-x-4 px-4 py-2">
                <span className="w-36 shrink-0 text-xs leading-5 text-muted">{formatIST(row.at, false)}</span>
                <span className="min-w-0 flex-1">{row.who}: {row.action} <span className="text-muted">{row.target}</span></span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

function Health({ name, ok, text, link }: { name: string; ok: boolean; text: string; link?: { href: string; label: string } }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5">
      <dt className="flex w-36 shrink-0 items-center gap-2">
        <span aria-hidden className={`h-2 w-2 rounded-full ${ok ? "bg-good" : "bg-warn"}`} />{name}
      </dt>
      <dd className="min-w-0 flex-1 basis-52 text-muted">{text}</dd>
      {link ? <Link className="text-xs underline" href={link.href}>{link.label}</Link> : null}
    </div>
  );
}
