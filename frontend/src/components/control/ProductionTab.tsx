"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Banner, StatusBadge } from "@/components/Shell";
import { actOnSlot, getProduction, ProductionView, SlotAction } from "@/lib/controlRoom";
import { formatIST } from "@/lib/labels";

const NAMES: Record<string, string> = { idea: "Idea", story: "Story", script: "Script", video: "Video", checked: "Checked", booked: "Booked" };

type Slot = ProductionView["slots"][number];
const ACTIONS: Record<SlotAction, string> = { retry: "Try again", another: "Use another idea", skip: "Leave empty", use: "Fill it", hold: "Stop: do not publish", release: "Let it go out" };
const BADGE = { making: ["accent", "being made"], yours: ["warn", "needs you"], ready: ["warn", "needs you"], leaving: ["good", "goes out by itself"], stuck: ["bad", "needs you"], booked: ["good", "booked"], skipped: ["neutral", "left empty"], missed: ["neutral", "missed"] } as const;

/** How far is each video? First the ones being made, then the coming publish times. */
export function ProductionTab({ stamp }: { stamp?: string }) {
  const [view, setView] = useState<ProductionView | null>(null);
  const [error, setError] = useState("");
  const [all, setAll] = useState(false);
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState("");
  useEffect(() => {
    getProduction().then((next) => {
      setView(next);
      setError("");
    }).catch((err: Error) => setError(err.message));
  }, [stamp]);
  const act = async (id: string, action: SlotAction) => {
    if (action === "another" && !window.confirm("Put this idea and its script away and start another one?")) return;
    setBusy(id);
    setProblem("");
    try {
      setView(await actOnSlot(id, action));
    } catch (err) {
      setProblem(err instanceof Error ? err.message : "That did not work");
    } finally {
      setBusy("");
    }
  };
  if (error) return <Banner tone="bad">{error}</Banner>;
  if (!view) return <p role="status" className="text-muted">Loading…</p>;
  const slots = all ? view.slots : view.slots.slice(0, 20);
  return (
    <div className="space-y-8">
      <section>
        <h2 className="mb-2 font-display text-2xl">Being made</h2>
        {view.making.length ? (
          <ul className="desk-card divide-y divide-line">
            {view.making.map((row) => (
              <li key={row.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
                <div className="min-w-0 flex-1 basis-52">
                  <p className="truncate text-sm font-medium">{row.title}</p>
                  <p className="text-xs text-muted">{[row.show, row.stage_label].filter(Boolean).join(" · ")}</p>
                </div>
                <Steps names={view.steps} done={row.steps_done} running={row.stage === "scripting" || row.stage === "rendering"} />
                <Link href={row.href} className={`text-xs underline ${row.needs_you ? "font-semibold text-accent" : ""}`}>{row.needs_you ? "Needs you: open" : "Open"}</Link>
              </li>
            ))}
          </ul>
        ) : <p className="desk-card p-6 text-center text-sm text-muted">No video is being made. Start one with + New video.</p>}
      </section>
      <section>
        <h2 className="font-display text-2xl">Coming publish times</h2>
        <p className="mb-2 text-sm text-muted">Next {view.days} days: {view.booked} booked, {view.empty} empty.</p>
        {problem ? <Banner tone="bad">{problem}</Banner> : null}
        {view.slots.length ? (
          <ul className="desk-card divide-y divide-line">
            {slots.map((slot) => (
              <SlotRow key={`${slot.show.id}-${slot.at}-${slot.format}`} slot={slot} steps={view.steps} busy={busy} act={act} />
            ))}
          </ul>
        ) : <p className="desk-card p-6 text-center text-sm text-muted">No show has a schedule. Set one under Schedule.</p>}
        {view.slots.length > slots.length ? <button type="button" className="mt-2 text-sm underline" onClick={() => setAll(true)}>Show all {view.slots.length}</button> : null}
      </section>
    </div>
  );
}

function SlotRow({ slot, steps, busy, act }: { slot: Slot; steps: string[]; busy: string; act: (id: string, action: SlotAction) => void }) {
  const { work } = slot;
  const badge = slot.booked ? BADGE.booked : work ? BADGE[work.status] : null;
  const title = slot.title || work?.title;
  const live = work && !slot.booked && work.status !== "skipped";
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5 text-sm">
      <span className="w-40 shrink-0 tabular-nums">{formatIST(slot.at, false)}</span>
      <span className="min-w-0 flex-1 basis-52">
        <span className="block truncate">{title || <span className="text-muted">No video yet</span>}</span>
        <span className="block text-xs text-muted">{slot.show.name}{slot.format === "long" ? " · long video" : ""}{!work && !slot.booked && slot.makes_itself ? " · starts 3 days before" : ""}</span>
        {live && work.note ? <span className={`block text-xs ${work.status === "stuck" ? "text-bad" : "text-muted"}`}>{work.note}</span> : null}
      </span>
      {live && work.title ? <Steps names={steps} done={work.steps_done} running={work.status === "making"} /> : null}
      {badge ? <StatusBadge tone={badge[0]}>{badge[1]}</StatusBadge> : <StatusBadge tone="warn">empty</StatusBadge>}
      {work && !slot.booked ? (
        <span className="flex basis-full flex-wrap gap-x-4 gap-y-1 text-xs sm:basis-auto">
          {live && work.href ? <Link href={work.href} className={`underline ${work.status === "yours" || work.status === "ready" ? "font-semibold text-accent" : ""}`}>{work.status === "yours" ? "Read the script" : work.status === "ready" ? "Watch and book" : work.status === "leaving" ? "Watch" : "Open"}</Link> : null}
          {work.actions.map((action) => (
            <button key={action} type="button" disabled={Boolean(busy)} className="underline disabled:opacity-50" onClick={() => act(work.id, action)}>{busy === work.id ? "…" : ACTIONS[action]}</button>
          ))}
        </span>
      ) : null}
    </li>
  );
}

function Steps({ names, done, running }: { names: string[]; done: number; running: boolean }) {
  return (
    <ol className="flex gap-1" aria-label={`${done} of ${names.length} steps done`}>
      {names.map((name, index) => (
        <li key={name} className="w-12 text-center text-[10px] text-muted">
          <span className={`mb-0.5 block h-1.5 rounded-full ${index < done ? "bg-good" : index === done && running ? "animate-pulse bg-accent" : "bg-black/10"}`} />
          {NAMES[name] || name}
        </li>
      ))}
    </ol>
  );
}
