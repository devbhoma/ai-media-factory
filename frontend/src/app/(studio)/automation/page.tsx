"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { pathLabel } from "@/components/content";
import { api, AutomationPlan, AutomationRun, AutomationSettingsView, ChannelAutomation } from "@/lib/api";
import { useAutomationUpdates } from "@/lib/realtime";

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
      setMessage("Automation settings saved.");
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

  return (
    <div>
      <PageHeader
        kicker="Studio"
        title="Automation"
        subtitle="A daily planner that picks topics, generates unique stories within your caps and budget, and leaves publishing to you."
        action={<PrimaryButton onClick={runNow} disabled={active}>{active ? "Running…" : "Run now"}</PrimaryButton>}
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}

      <div className="mb-4 grid gap-3 sm:grid-cols-4">
        <Tile label="Scheduled runs" value={draft.enabled ? `Daily ${String(draft.run_hour_ist).padStart(2, "0")}:15 IST` : "Off"} />
        <Tile label="Stories today" value={`${view.stories_today}${draft.daily_story_cap ? ` / ${draft.daily_story_cap}` : ""}`} />
        <Tile label="Waiting for review / script" value={`${view.pending_stories} / ${draft.max_pending_stories}`} />
        <Tile label="Spend this month" value={`$${view.month_spend_usd.toFixed(2)}${draft.monthly_budget_usd ? ` / $${draft.monthly_budget_usd}` : ""}`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-[1.1fr_1fr]">
        <section className="desk-card space-y-5 p-5">
          <div>
            <label className="flex items-center gap-2 text-base font-medium">
              <input type="checkbox" checked={draft.enabled} onChange={(e) => set("enabled", e.target.checked)} />
              Run automatically every day
            </label>
            <p className="mt-1 text-xs text-muted">Only topics with automation switched on (Topic → Automation tab) are considered.</p>
          </div>

          <fieldset className="grid gap-4 sm:grid-cols-2">
            {number("run_hour_ist", "Run hour (IST)", 0, 23, "The run starts at quarter past this hour.")}
            {number("max_topics_per_run", "Topics per run", 1, 30, "How many topics get new stories each day.")}
            {number("daily_story_cap", "Daily story cap", 0, 200, "All story generation, manual included. 0 = no cap.")}
            {number("max_pending_stories", "Max backlog", 1, 500, "Pause generation while this many stories wait for review or scripting.")}
            {number("monthly_budget_usd", "Monthly AI budget (USD)", 0, 100000, "Stops generation once reached. 0 = no budget.", 0.5)}
            <label className="block text-sm">
              Exploration share: {Math.round(draft.explore_ratio * 100)}%
              <input type="range" min={0} max={1} step={0.05} className="mt-3 w-full" value={draft.explore_ratio}
                onChange={(e) => set("explore_ratio", Number(e.target.value))} />
              <span className="text-xs text-muted">Slots reserved for topics without results yet, so new ideas get a chance.</span>
            </label>
          </fieldset>

          <fieldset className="space-y-3 border-t border-line pt-4">
            <legend className="font-display text-xl">Hands-off steps</legend>
            <Toggle checked={draft.auto_accept_topics} onChange={(v) => set("auto_accept_topics", v)}
              label="Accept strong research topics automatically" hint={`Trend score ≥ ${draft.auto_accept_min_score}. They join automation with default settings.`}>
              {draft.auto_accept_topics ? (
                <input type="number" min={0} max={100} className="field mt-1 w-24 py-1.5" value={draft.auto_accept_min_score}
                  onChange={(e) => set("auto_accept_min_score", Number(e.target.value))} />
              ) : null}
            </Toggle>
            <div className="text-sm">
              Auto-approve threshold (predicted score)
              <input type="number" min={0} max={100} className="field mt-1 w-24 py-1.5" value={draft.auto_approve_min_score}
                onChange={(e) => set("auto_approve_min_score", Number(e.target.value))} />
              <p className="text-xs text-muted">Only for topics that don&apos;t require approval. Flagged stories are never auto-approved.</p>
            </div>
            <Toggle checked={draft.auto_script} onChange={(v) => set("auto_script", v)}
              label="Draft scripts for approved stories" hint="Only for topics that also allow auto-script, within the daily script cap." />
            <Toggle checked={draft.auto_produce} onChange={(v) => set("auto_produce", v)}
              label="Start rendering automatically"
              hint="Needs script approval switched off below. Scripts with fact claims always wait for you." />
          </fieldset>

          <fieldset className="grid gap-4 border-t border-line pt-4 sm:grid-cols-3">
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

          <p className="rounded-xl bg-black/[0.03] px-3 py-2 text-xs text-muted">Publishing is always manual. Automation never uploads to YouTube.</p>
          <PrimaryButton onClick={save} disabled={saving}>{saving ? "Saving…" : "Save automation settings"}</PrimaryButton>
        </section>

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
                Nothing to generate. Switch on automation for some <Link className="underline" href="/topics?automated=false">topics</Link>, or wait for caps to reset.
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
                <summary className="cursor-pointer">{plan.candidates.length - plan.selected.length} other eligible topics</summary>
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
                      {run.summary.topics_accepted?.length ? `${run.summary.topics_accepted.length} topics accepted · ` : ""}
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
