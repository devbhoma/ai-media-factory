"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { pathLabel } from "@/components/content";
import { api, AutomationPlan, AutomationRun, AutomationSettingsView, ChannelAutomation, FactCheckMode, PublishPrivacy } from "@/lib/api";
import { useAutomationUpdates } from "@/lib/realtime";

import { SettingsTabs } from "@/components/ChannelTabs";
const FACT_CHECK_MODES: Array<{ value: FactCheckMode; label: string; hint: string }> = [
  { value: "llm", label: "AI checks, I review doubts", hint: "A second AI pass checks every claim. Only videos with doubtful claims wait for you." },
  { value: "review", label: "I review every fact", hint: "Any video that states facts waits in the Inbox until you approve it." },
  { value: "off", label: "No fact check", hint: "Trust the script. Best for pure fiction and stories without real-world claims." },
];

const BUCKET_TONES = { proven: "good", experimental: "accent", underperforming: "warn" } as const;

export default function AutomationPage() {
  const [view, setView] = useState<AutomationSettingsView | null>(null);
  const [draft, setDraft] = useState<ChannelAutomation | null>(null);
  const [caps, setCaps] = useState({ daily_script_cap: 3, daily_render_cap: 2, approval_required: true });
  const [plan, setPlan] = useState<AutomationPlan | null>(null);
  const [runs, setRuns] = useState<AutomationRun[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);
  const [newSlot, setNewSlot] = useState("");

  const load = useCallback(async () => {
    const [settings, nextPlan, history] = await Promise.all([
      api<AutomationSettingsView>("/api/automation/settings"),
      api<AutomationPlan>("/api/automation/plan"),
      api<AutomationRun[]>("/api/automation/runs"),
    ]);
    setView(settings);
    setDraft(settings.settings);
    setCaps({
      daily_script_cap: settings.daily_script_cap,
      daily_render_cap: settings.daily_render_cap,
      approval_required: settings.approval_required,
    });
    setPlan(nextPlan);
    setRuns(history);
  }, []);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [load]);

  useAutomationUpdates({
    onRun: (run) => {
      setRuns((current) => [run, ...current.filter((item) => item.id !== run.id)]);
      if (run.status === "completed") {
        setMessage(`Automation finished: ${run.summary.stories_created ?? 0} stories created.`);
        load().catch(() => {});
      }
      if (run.status === "failed") setError(run.error || "Automation run failed");
    },
    onResync: () => load().catch(() => {}),
  });

  async function save() {
    if (!draft) return;
    setSaving(true);
    setError("");
    setMessage("");
    try {
      await api("/api/automation/settings", { method: "PATCH", body: JSON.stringify({ ...draft, ...caps }) });
      setMessage("Autopilot settings saved.");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save");
    } finally {
      setSaving(false);
    }
  }

  async function runNow() {
    setError("");
    setMessage("");
    try {
      const run = await api<AutomationRun>("/api/automation/runs", { method: "POST" });
      setRuns((current) => [run, ...current.filter((item) => item.id !== run.id)]);
      setMessage("Automation run started.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start a run");
    }
  }

  if (!view || !draft) return error ? <Banner tone="bad">{error}</Banner> : <p className="text-muted">Loading automation…</p>;

  const set = <K extends keyof ChannelAutomation>(key: K, value: ChannelAutomation[K]) => setDraft({ ...draft, [key]: value });
  const active = runs.some((run) => run.status === "queued" || run.status === "running");

  const number = (key: keyof ChannelAutomation, label: string, min: number, max: number, hint: string, step = 1) => (
    <label className="block text-sm">
      {label}
      <input type="number" min={min} max={max} step={step} className="field mt-1" value={draft[key] as number}
        onChange={(e) => set(key, Number(e.target.value) as never)} />
      <span className="text-xs text-muted">{hint}</span>
    </label>
  );

  const slotsValid = /^([01]\d|2[0-3]):[0-5]\d$/;
  function addSlot() {
    if (!draft) return;
    const value = newSlot.trim();
    if (!slotsValid.test(value)) {
      setError("Publish slots look like 18:30 (24-hour, IST).");
      return;
    }
    setError("");
    if (!(draft.publish_slots_ist || []).includes(value)) set("publish_slots_ist", [...(draft.publish_slots_ist || []), value].sort());
    setNewSlot("");
  }

  return (
    <div>
      <SettingsTabs />
      <PageHeader
        kicker="Settings"
        title="Autopilot"
        subtitle="Finds ideas, writes stories and scripts, renders videos and, if you allow it, publishes them. Everything it can't decide lands in your Inbox."
        action={<PrimaryButton onClick={runNow} disabled={active}>{active ? "Running…" : "Run now"}</PrimaryButton>}
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}

      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Tile label="Autopilot" value={draft.enabled ? `Daily ${String(draft.run_hour_ist).padStart(2, "0")}:15 IST` : "Off"} />
        <Tile label="Stories today" value={`${view.stories_today}${draft.daily_story_cap ? ` / ${draft.daily_story_cap}` : ""}`} />
        <Tile label="Waiting for review / script" value={`${view.pending_stories} / ${draft.max_pending_stories}`} />
        <Tile label="Spend this month" value={`$${view.month_spend_usd.toFixed(2)}${draft.monthly_budget_usd ? ` / $${draft.monthly_budget_usd}` : ""}`} />
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1.1fr_1fr]">
        <div className="space-y-4">
          <section className="desk-card space-y-4 p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="font-display text-2xl">Autopilot</h2>
                <p className="text-xs text-muted">The master switch. While it is off nothing runs on its own.</p>
              </div>
              <Switch checked={draft.enabled} onChange={(v) => set("enabled", v)} label={draft.enabled ? "On" : "Off"} />
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <label className="block text-sm">
                Daily run (IST)
                <select className="field mt-1" value={draft.run_hour_ist} onChange={(e) => set("run_hour_ist", Number(e.target.value))}>
                  {Array.from({ length: 24 }, (_, h) => (
                    <option key={h} value={h}>{String(h).padStart(2, "0")}:15</option>
                  ))}
                </select>
                <span className="text-xs text-muted">The run starts at quarter past this hour.</span>
              </label>
              <div className="space-y-2 pt-1">
                <Toggle checked={draft.research_first} onChange={(v) => set("research_first", v)}
                  label="Research trends first" hint="Scan feeds at the start of the run if today's research hasn't happened yet." />
                <Toggle checked={draft.catalog_fallback} onChange={(v) => set("catalog_fallback", v)}
                  label="Fall back to evergreen ideas" hint="When research finds too few strong ideas, use the catalog backlog." />
              </div>
            </div>
          </section>

          <section className="desk-card space-y-4 p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="font-display text-2xl">Publishing</h2>
                <p className="mt-1 max-w-md text-sm text-muted">
                  {draft.auto_publish
                    ? "On: videos that pass quality and fact checks publish to the next slot automatically."
                    : "Off: they wait in the Inbox for Approve & schedule."}
                </p>
              </div>
              <Switch checked={draft.auto_publish} onChange={(v) => set("auto_publish", v)} label={draft.auto_publish ? "Auto-publish on" : "Auto-publish off"} />
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <label className="block text-sm">
                Default visibility
                <select className="field mt-1" value={draft.publish_privacy} onChange={(e) => set("publish_privacy", e.target.value as PublishPrivacy)}>
                  <option value="scheduled">Scheduled: private until the slot, then public</option>
                  <option value="public">Public immediately</option>
                  <option value="unlisted">Unlisted</option>
                  <option value="private">Private</option>
                </select>
                <span className="text-xs text-muted">Used by Approve &amp; schedule and by auto-publish.</span>
              </label>
              <div className="text-sm">
                Publish slots (IST)
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {(draft.publish_slots_ist || []).map((slot) => (
                    <span key={slot} className="inline-flex items-center gap-1 rounded-full border border-line bg-card px-2.5 py-1 text-xs font-medium">
                      {slot}
                      <button type="button" aria-label={`Remove ${slot}`} className="text-muted hover:text-bad"
                        onClick={() => set("publish_slots_ist", (draft.publish_slots_ist || []).filter((item) => item !== slot))}>
                        ×
                      </button>
                    </span>
                  ))}
                  {!(draft.publish_slots_ist || []).length ? <span className="text-xs text-muted">None (18:30 is used)</span> : null}
                </div>
                <div className="mt-2 flex gap-1.5">
                  <input type="time" className="field py-1.5 text-sm" value={newSlot} onChange={(e) => setNewSlot(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addSlot(); } }} />
                  <GhostButton type="button" className="shrink-0 px-3 py-1.5 text-xs" onClick={addSlot} disabled={!newSlot || (draft.publish_slots_ist || []).length >= 12}>
                    Add slot
                  </GhostButton>
                </div>
                <span className="text-xs text-muted">One video per slot. Up to 12 a day.</span>
              </div>
            </div>
            <fieldset>
              <legend className="text-sm">Fact check</legend>
              <div className="mt-1 grid grid-cols-1 gap-2 sm:grid-cols-3">
                {FACT_CHECK_MODES.map((mode) => (
                  <label key={mode.value}
                    className={`cursor-pointer rounded-2xl border p-3 text-sm transition ${draft.fact_check === mode.value ? "border-accent bg-accent/10" : "border-line bg-white/60 hover:border-ink/40"}`}>
                    <span className="flex items-center gap-2 font-medium">
                      <input type="radio" name="fact_check" value={mode.value} checked={draft.fact_check === mode.value}
                        onChange={() => set("fact_check", mode.value)} />
                      {mode.label}
                    </span>
                    <span className="mt-1 block text-xs text-muted">{mode.hint}</span>
                  </label>
                ))}
              </div>
            </fieldset>
          </section>

          <section className="desk-card space-y-4 p-5">
            <h2 className="font-display text-2xl">Limits</h2>
            <fieldset className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              {number("max_scripts_per_run", "Scripts per run", 0, 50, "Drafted each run. 0 = none.")}
              {number("max_renders_per_run", "Renders per run", 0, 20, "Videos rendered each run.")}
              {number("monthly_budget_usd", "Monthly AI budget (USD)", 0, 100000, "Stops spending once reached. 0 = no budget.", 0.5)}
            </fieldset>
          </section>

          <details className="desk-card group p-5">
            <summary className="cursor-pointer list-none font-display text-2xl">
              Advanced <span className="font-sans text-xs text-muted group-open:hidden">(ideas, stories, approvals, daily caps)</span>
            </summary>
            <div className="mt-4 space-y-5">
              <fieldset className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                {number("max_topics_per_run", "Ideas per run", 1, 30, "How many ideas get new stories each day.")}
                {number("daily_story_cap", "Daily story cap", 0, 200, "All story generation, manual included. 0 = no cap.")}
                {number("max_pending_stories", "Max backlog", 1, 500, "Pause generation while this many stories wait for review or scripting.")}
                <label className="block text-sm">
                  Exploration share: {Math.round(draft.explore_ratio * 100)}%
                  <input type="range" min={0} max={1} step={0.05} className="mt-3 w-full" value={draft.explore_ratio}
                    onChange={(e) => set("explore_ratio", Number(e.target.value))} />
                  <span className="text-xs text-muted">Slots reserved for ideas without results yet, so new ideas get a chance.</span>
                </label>
              </fieldset>

              <fieldset className="space-y-3 border-t border-line pt-4">
                <legend className="font-display text-xl">Hands-off steps</legend>
                <Toggle checked={draft.auto_accept_topics} onChange={(v) => set("auto_accept_topics", v)}
                  label="Accept strong researched ideas automatically" hint={`Trend score ≥ ${draft.auto_accept_min_score}. They join automation with default settings.`}>
                  {draft.auto_accept_topics ? (
                    <input type="number" min={0} max={100} className="field mt-1 w-24 py-1.5" value={draft.auto_accept_min_score}
                      onChange={(e) => set("auto_accept_min_score", Number(e.target.value))} />
                  ) : null}
                </Toggle>
                <div className="text-sm">
                  Auto-approve threshold (predicted score)
                  <input type="number" min={0} max={100} className="field mt-1 w-24 py-1.5" value={draft.auto_approve_min_score}
                    onChange={(e) => set("auto_approve_min_score", Number(e.target.value))} />
                  <p className="text-xs text-muted">Only for ideas that don&apos;t require approval. Flagged stories are never auto-approved.</p>
                </div>
                <Toggle checked={draft.auto_script} onChange={(v) => set("auto_script", v)}
                  label="Draft scripts for approved stories" hint="Only for ideas that also allow auto-script, within the script caps." />
                <Toggle checked={draft.auto_produce} onChange={(v) => set("auto_produce", v)}
                  label="Approve scripts and render automatically"
                  hint="Needs script approval switched off below. Videos still stop for review unless auto-publish is on." />
              </fieldset>

              <fieldset className="grid grid-cols-1 gap-4 border-t border-line pt-4 sm:grid-cols-3">
                <label className="block text-sm">
                  Daily script cap
                  <input type="number" min={1} max={20} className="field mt-1" value={caps.daily_script_cap}
                    onChange={(e) => setCaps({ ...caps, daily_script_cap: Number(e.target.value) })} />
                </label>
                <label className="block text-sm">
                  Daily render cap
                  <input type="number" min={1} max={5} className="field mt-1" value={caps.daily_render_cap}
                    onChange={(e) => setCaps({ ...caps, daily_render_cap: Number(e.target.value) })} />
                </label>
                <label className="flex items-center gap-2 pt-6 text-sm">
                  <input type="checkbox" checked={caps.approval_required} onChange={(e) => setCaps({ ...caps, approval_required: e.target.checked })} />
                  Scripts need my approval
                </label>
              </fieldset>
            </div>
          </details>

          <div className="sticky bottom-16 lg:bottom-3 z-10 flex justify-end">
            <PrimaryButton onClick={save} disabled={saving} className="px-6 py-3 shadow-desk">{saving ? "Saving…" : "Save autopilot settings"}</PrimaryButton>
          </div>
        </div>

        <div className="space-y-4">
          <section className="desk-card p-5">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-display text-2xl">Today&apos;s plan</h2>
              <GhostButton className="px-3 py-1.5 text-xs" onClick={() => api<AutomationPlan>("/api/automation/plan").then(setPlan).catch(() => {})}>
                Refresh
              </GhostButton>
            </div>
            <p className="text-xs text-muted">A preview of what a run would do now. Scores mix actual results (45%), trend (25%) and freshness (20%), minus backlog.</p>
            {plan?.notes.map((note) => <Banner key={note}>{note}</Banner>)}
            {plan && plan.selected.length === 0 ? (
              <p className="mt-3 text-sm text-muted">
                Nothing to generate. Switch on automation for some <Link className="underline" href="/topics?automated=false">ideas</Link>, or wait for caps to reset.
              </p>
            ) : null}
            <ul className="mt-3 space-y-2">
              {plan?.selected.map((item) => (
                <li key={item.topic_id} className="rounded-2xl bg-black/[0.03] p-3 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Link className="font-medium hover:underline" href={`/topics/${item.topic_id}`}>{item.title}</Link>
                    <span className="font-display text-xl">{item.count ?? 0} <span className="text-xs text-muted">stories</span></span>
                  </div>
                  <p className="text-[11px] text-muted">{pathLabel(item.category_path)}</p>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    <StatusBadge tone={BUCKET_TONES[item.bucket]}>{item.bucket}</StatusBadge>
                    <StatusBadge>{item.evergreen ? "evergreen" : "trending"}</StatusBadge>
                    <StatusBadge>{item.basis === "actual" ? "based on actual results" : "no results yet"}</StatusBadge>
                  </div>
                  <p className="mt-1 text-xs text-muted">{item.reasons.join(" · ")}</p>
                </li>
              ))}
            </ul>
            {plan && plan.candidates.length > plan.selected.length ? (
              <details className="mt-3 text-xs text-muted">
                <summary className="cursor-pointer">{plan.candidates.length - plan.selected.length} other eligible ideas</summary>
                <ul className="mt-1 space-y-0.5">
                  {plan.candidates.filter((c) => !plan.selected.some((s) => s.topic_id === c.topic_id)).map((item) => (
                    <li key={item.topic_id}>{item.title} · score {item.score.toFixed(2)} · {item.bucket}</li>
                  ))}
                </ul>
              </details>
            ) : null}
          </section>

          <section className="desk-card p-5">
            <h2 className="font-display text-2xl">Run history</h2>
            {runs.length === 0 ? <p className="mt-2 text-sm text-muted">No runs yet.</p> : null}
            <ul className="mt-2 space-y-2">
              {runs.map((run) => (
                <li key={run.id} className="rounded-2xl bg-black/[0.03] p-3 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span>
                      {run.started_at ? new Date(run.started_at).toLocaleString() : run.run_date} · {run.trigger}
                    </span>
                    <StatusBadge tone={run.status === "completed" ? "good" : run.status === "failed" ? "bad" : "accent"}>{run.status}</StatusBadge>
                  </div>
                  {run.status === "completed" ? (
                    <p className="mt-1 text-xs text-muted">
                      {run.summary.stories_created ?? 0} stories · {run.summary.stories_approved?.length ?? 0} auto-approved ·{" "}
                      {run.summary.scripts_drafted?.length ?? 0} scripts · {run.summary.renders_started?.length ?? 0} renders ·{" "}
                      {run.summary.topics_accepted?.length ? `${run.summary.topics_accepted.length} ideas accepted · ` : ""}
                      ${(run.summary.cost_usd ?? 0).toFixed(4)}
                    </p>
                  ) : null}
                  {run.error ? <p className="mt-1 text-xs text-bad">{run.error}</p> : null}
                  {run.summary.skipped?.length ? (
                    <p className="mt-1 text-xs text-warn">Skipped: {run.summary.skipped.map((s) => `${s.title} (${s.reason})`).join("; ")}</p>
                  ) : null}
                  {run.summary.notes?.length ? <p className="mt-1 text-xs text-muted">{run.summary.notes.join(" ")}</p> : null}
                </li>
              ))}
            </ul>
          </section>
        </div>
      </div>
    </div>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="desk-card p-4">
      <p className="text-[11px] uppercase tracking-wide text-muted">{label}</p>
      <p className="mt-1 font-display text-2xl">{value}</p>
    </div>
  );
}

function Switch({ checked, onChange, label }: { checked: boolean; onChange: (value: boolean) => void; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onChange(!checked)}
      className="inline-flex shrink-0 items-center gap-2 text-sm font-medium"
    >
      <span className={`relative h-7 w-12 rounded-full transition ${checked ? "bg-good" : "bg-ink/20"}`}>
        <span className={`absolute top-1 h-5 w-5 rounded-full bg-white shadow transition-all ${checked ? "left-6" : "left-1"}`} />
      </span>
      {label}
    </button>
  );
}

function Toggle({
  checked,
  onChange,
  label,
  hint,
  children,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  hint: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="text-sm">
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
        {label}
      </label>
      <p className="ml-6 text-xs text-muted">{hint}</p>
      {children ? <div className="ml-6">{children}</div> : null}
    </div>
  );
}
