"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Banner, GhostButton, PrimaryButton } from "@/components/Shell";
import {
  Clash, Effect, Format, getSchedule, minuteText, Plan, PlannedSlot, previewSchedule, saveSchedule, ScheduledShow, ScheduleView, takeTurns,
} from "@/lib/controlRoom";
import { formatIST } from "@/lib/labels";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const FORMAT_NAME: Record<Format, string> = { short: "Shorts", long: "Long videos" };

/** What is planned: every show's Shorts and long videos, and where two of them meet. */
export function ScheduleTab() {
  const [view, setView] = useState<ScheduleView | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const load = useCallback(() => getSchedule().then((next) => {
    setView(next);
    setError("");
  }).catch((err: Error) => setError(err.message)), []);
  useEffect(() => {
    load();
  }, [load]);

  if (!view) return error ? <Banner tone="bad">{error}</Banner> : <p role="status" className="text-muted">Loading…</p>;
  const { totals } = view;
  return (
    <section className="space-y-4">
      {error ? <Banner tone="bad">{error}</Banner> : null}
      <p className="text-sm text-muted">
        {totals.shorts_a_week} Shorts{totals.long_a_week ? ` and ${totals.long_a_week} long` : ""} a week, about {minuteText(totals.minutes_a_week)} of work for this Mac.
        These are publish times (India time). A show that makes its videos by itself starts them 3 days before. Finished videos wait for you, unless the show is fully automatic.
      </p>
      {view.clashes.map((clash) => <ClashNote key={`${clash.a.id}${clash.a.format}${clash.b.id}${clash.b.format}`} clash={clash} onDone={load} />)}
      <ul className="desk-card divide-y divide-line">
        {view.shows.map((show) => (
          <li key={show.id} className="px-4 py-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <div className="min-w-0 flex-1 basis-56">
                <Link href={`/shows/${show.id}`} className="font-medium hover:underline">{show.name}</Link>
                <p className="text-xs text-muted">Shorts: {show.short.on ? show.short.rule : "off"} · Long: {show.long.on ? show.long.rule : "off"}</p>
                <p className="text-xs text-muted">{show.short.on && show.short.make ? `Makes its Shorts by itself · ${checksText(show.short)}` : "You start each video"}{show.spare ? ` · ${show.spare} finished, not booked` : ""}</p>
              </div>
              <Week slots={show.week} />
              <GhostButton type="button" className="!px-3 !py-1 !text-xs" aria-expanded={editing === show.id} aria-label={`Change the schedule of ${show.name}`} onClick={() => setEditing(editing === show.id ? null : show.id)}>
                {editing === show.id ? "Close" : "Change"}
              </GhostButton>
            </div>
            {editing === show.id ? <Editor show={show} onSaved={(next) => {
              setView(next);
              setEditing(null);
            }} /> : null}
          </li>
        ))}
      </ul>
      {view.shows.length ? <p className="text-xs text-muted">Next 7 days: <Dot booked /> booked, <Dot /> empty.</p> : <p className="text-sm text-muted">There are no active shows.</p>}
    </section>
  );
}

function checksText(plan: Plan): string {
  if (plan.check_script && plan.check_video) return "you check the script and the video";
  if (plan.check_script) return "you check the script, then it is published by itself";
  return plan.check_video ? "you check the video" : "fully automatic, also publishing";
}

function Dot({ booked = false }: { booked?: boolean }) {
  return <span aria-hidden className={`inline-block h-2.5 w-2.5 rounded-full align-middle ${booked ? "bg-good" : "border border-warn bg-transparent"}`} />;
}

function Week({ slots }: { slots: PlannedSlot[] }) {
  if (!slots.length) return <span className="text-xs text-muted">nothing planned</span>;
  const booked = slots.filter((slot) => slot.booked && !slot.other_show).length;
  return (
    <span className="flex items-center gap-1" role="img" aria-label={`Next 7 days: ${booked} of ${slots.length} booked`}>
      {slots.map((slot) => {
        const mine = slot.booked && !slot.other_show;
        return <span key={`${slot.at}${slot.format}`} title={`${formatIST(slot.at, false)}: ${mine ? slot.title : slot.other_show ? "taken by another show" : "empty"}`}><Dot booked={mine} /></span>;
      })}
    </span>
  );
}

function ClashNote({ clash, onDone }: { clash: Clash; onDone: () => void }) {
  const [plan, setPlan] = useState<Array<{ id: string; name: string; rule: string }> | null>(null);
  const [error, setError] = useState("");
  const run = async (save: boolean) => {
    try {
      const { shows } = await takeTurns(clash.a.id, clash.b.id, save);
      setPlan(shows);
      if (save) onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work");
    }
  };
  const name = (side: Clash["a"]) => `${side.name}${side.format === "long" ? " (long)" : ""}`;
  return (
    <div className="rounded-2xl border border-warn/30 bg-[#fff6e8] px-4 py-3 text-sm">
      <p><strong>{clash.a.id === clash.b.id ? `${clash.a.name}: Shorts and long videos` : `${name(clash.a)} and ${name(clash.b)}`}</strong> have the same time: {clash.when}. Only one video can go out at a time.</p>
      {plan ? (
        <div className="mt-2 space-y-1">
          {plan.map((row) => <p key={row.id}>{row.name}: {row.rule}</p>)}
          <span className="mt-2 flex gap-2">
            <PrimaryButton type="button" className="!px-3 !py-1 !text-xs" onClick={() => run(true)}>Save this</PrimaryButton>
            <GhostButton type="button" className="!px-3 !py-1 !text-xs" onClick={() => setPlan(null)}>Cancel</GhostButton>
          </span>
        </div>
      ) : clash.can_take_turns ? <button type="button" className="mt-1 underline" onClick={() => run(false)}>Let them take turns</button> : null}
      {error ? <p className="mt-1 text-bad">{error}</p> : null}
    </div>
  );
}

function Editor({ show, onSaved }: { show: ScheduledShow; onSaved: (view: ScheduleView) => void }) {
  const [plans, setPlans] = useState<Record<Format, Plan>>({ short: show.short, long: show.long });
  const [effect, setEffect] = useState<Effect | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const change = (format: Format, values: Partial<Plan>) => setPlans((current) => ({ ...current, [format]: { ...current[format], ...values } }));

  useEffect(() => { // the effect, while the days are being chosen
    let current = true;
    const timer = setTimeout(() => {
      previewSchedule(show.id, plans).then((next) => {
        if (!current) return;
        setEffect(next);
        setError("");
      }).catch((err: Error) => {
        if (!current) return;
        setEffect(null);
        setError(err.message);
      });
    }, 300);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [plans, show.id]);

  const save = async () => {
    setBusy(true);
    try {
      onSaved(await saveSchedule(show.id, plans));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save");
      setBusy(false);
    }
  };
  return (
    <div className="mt-3 space-y-4 border-t border-line pt-4">
      <div className="grid gap-6 md:grid-cols-2">
        {(["short", "long"] as const).map((format) => <PlanFields key={format} format={format} plan={plans[format]} show={show} change={(values) => change(format, values)} />)}
      </div>
      <div aria-live="polite" className="text-sm">
        {error ? <p className="text-bad">{error}</p> : effect ? (
          <>
            <p>{effect.shorts_a_week} Shorts and {effect.long_a_week} long a week, about {minuteText(effect.minutes_a_week)} of work for this Mac.</p>
            {effect.clashes.map((clash) => (
              <p key={clash.a.id + clash.a.format + clash.b.id + clash.b.format} className="text-warn">
                Same time as {clash.a.id === clash.b.id ? "its own other videos" : clash.a.id === show.id ? clash.b.name : clash.a.name}: {clash.when}
              </p>
            ))}
          </>
        ) : null}
      </div>
      <PrimaryButton type="button" disabled={busy || Boolean(error)} onClick={save}>{busy ? "Saving…" : "Save schedule"}</PrimaryButton>
    </div>
  );
}

function PlanFields({ format, plan, show, change }: { format: Format; plan: Plan; show: ScheduledShow; change: (values: Partial<Plan>) => void }) {
  const times = plan.times.length ? plan.times : [""];
  const label = FORMAT_NAME[format];
  return (
    <fieldset className="min-w-0 space-y-3">
      <legend className="sr-only">{label}</legend>
      <label className="flex items-center gap-2 font-medium">
        <input type="checkbox" checked={plan.on} onChange={(event) => change({ on: event.target.checked })} /> {label}
      </label>
      <div className={plan.on ? "space-y-3" : "space-y-3 opacity-50"}>
        <div className="flex flex-wrap gap-1">
          {DAYS.map((day, index) => {
            const on = plan.days.includes(index);
            return (
              <button key={day} type="button" aria-pressed={on} disabled={!plan.on} onClick={() => change({ days: on ? plan.days.filter((d) => d !== index) : [...plan.days, index].sort() })}
                className={`rounded-full border px-2.5 py-1 text-xs ${on ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted"}`}>
                {day}
              </button>
            );
          })}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {times.map((time, index) => (
            <span key={index} className="flex items-center gap-1">
              <input type="time" aria-label={`${label}: time ${index + 1}`} disabled={!plan.on} value={time} className="rounded-lg border border-line bg-[#fffdf8] px-2 py-1 text-sm"
                onChange={(event) => change({ times: times.map((old, at) => (at === index ? event.target.value : old)).filter(Boolean) })} />
              {times.length > 1 ? <button type="button" aria-label={`Remove time ${time}`} disabled={!plan.on} className="px-1 text-muted hover:text-ink" onClick={() => change({ times: times.filter((_, at) => at !== index) })}>×</button> : null}
            </span>
          ))}
          {plan.times.length && plan.times.length < 4 ? <button type="button" disabled={!plan.on} className="text-xs underline" onClick={() => change({ times: [...plan.times, nextFree(plan.times)] })}>Add a time</button> : null}
        </div>
        {format === "long" ? (
          <label className="block text-sm">
            <span className="mb-1 block text-xs text-muted">Made from</span>
            <select disabled={!plan.on} value={plan.source} onChange={(event) => change({ source: event.target.value as Plan["source"] })} className="rounded-lg border border-line bg-[#fffdf8] px-2 py-1 text-sm">
              <option value="joined">Finished Shorts, joined</option>
              <option value="prepared">A prepared story or concert</option>
            </select>
            {plan.source === "joined" ? <span className="mt-1 block text-xs text-muted">{show.joinable} finished Shorts to join; at least {show.join_needs} are needed.</span> : null}
          </label>
        ) : null}
        {format === "short" ? (
          <div>
            <label className="flex items-center gap-2 text-sm font-medium"><input type="checkbox" disabled={!plan.on || Boolean(show.note)} checked={plan.make && !show.note} onChange={(event) => change({ make: event.target.checked })} /> Make the videos by itself</label>
            <p className="ml-6 text-xs text-muted">Starts 3 days before each time, one video per time.</p>
          </div>
        ) : <p className="text-xs text-muted">Long videos are not made by themselves yet. These days are only saved.</p>}
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!plan.on} checked={plan.check_script} onChange={(event) => change({ check_script: event.target.checked })} /> I check the script</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!plan.on} checked={plan.check_video} onChange={(event) => change({ check_video: event.target.checked })} /> I check the video</label>
        {format === "short" && plan.on && plan.make && !plan.check_script ? <p className="ml-6 text-xs text-muted">The app reads each script instead. A weak one is written again, then replaced by another idea.</p> : null}
        {format === "short" && plan.on && plan.make && !plan.check_video ? <p className="ml-6 text-xs text-muted">Finished videos go to YouTube by themselves, about 12 hours before their time. Until then you can stop each one under Production. A video with a warning still waits for you.</p> : null}
        {format === "short" && plan.on && !plan.make && !(plan.check_script && plan.check_video) ? <p className="ml-6 text-xs text-muted">This only counts for videos the show makes by itself.</p> : null}
        {format === "short" && show.note ? <p className="text-xs text-warn">{show.note}</p> : null}
      </div>
    </fieldset>
  );
}

function nextFree(times: string[]): string {
  const hours = times.map((time) => Number(time.slice(0, 2)));
  const hour = [19, 13, 17, 11, 9, 15, 21].find((option) => !hours.includes(option)) ?? 8;
  return `${String(hour).padStart(2, "0")}:00`;
}
